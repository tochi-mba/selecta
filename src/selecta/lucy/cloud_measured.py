"""What analysis measured about a Cloud account's songs, read for Lucy (ADR-0490 phase 4).

One query over the engine store's `analysis` table with the member's own corrections
(`song_overrides`) laid over it, so the tempo and key are the ones the member hears. A row gives
the tempo, the key, the energy, the loudness (LUFS), whether the tempo holds steady, and the
sections analysis found. Nothing is guessed: an unmeasured fact is None.

The read is scoped to the workspace by its own filter and by PostgreSQL's row-level security.
A database with no engine store yet has nothing measured, never an error: inside a caller's
transaction the query runs in a savepoint, so a missing table cannot spoil the transaction.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from selecta.lucy import policy
from selecta.persistence import transaction

log = logging.getLogger("selecta.lucy.cloud")

PAGE = 1000
"""Rows per read of a whole account."""
PAGES = 20
"""Pages read at most: as many songs as an account may have measured facts for."""
BATCH = 500
"""Song ids per read of chosen songs; safely under every bound-variable limit."""
SECTIONS = 16
"""Sections kept per song, in play order."""


def _sections(raw: Any) -> tuple[dict[str, Any], ...] | None:
    """Analysis's sections as small typed dicts: label, first and last bar, energy."""
    if not raw:
        return None
    try:
        found = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return None
    if not isinstance(found, list):
        return None
    kept: list[dict[str, Any]] = []
    for part in found[:SECTIONS]:
        if not isinstance(part, Mapping):
            continue
        start, end = part.get("start_bar"), part.get("end_bar")
        if not isinstance(start, int) or not isinstance(end, int):
            continue
        energy = part.get("energy")
        kept.append({
            "label": policy.clean_text(part.get("label"), 16) or "section",
            "start_bar": start, "end_bar": end,
            "energy": round(float(energy), 3) if isinstance(energy, int | float) else None,
        })
    return tuple(kept) or None


def _number(value: Any, digits: int) -> float | None:
    return round(float(value), digits) if isinstance(value, int | float) else None


def fact_of(row: Mapping[str, Any]) -> dict[str, Any]:
    """One song's measured facts, the member's corrections first."""
    bpm = row["override_bpm"] or row["bpm"]
    steady = row["constant_tempo"]
    grid_conf = _number(row.get("grid_confidence"), 3)
    key_conf = _number(row.get("key_confidence"), 3)
    sections = _sections(row["sections"])
    intro_bars = 0
    outro_bars = 0
    if sections:
        if sections[0]["label"] == "intro":
            intro_bars = max(0, sections[0]["end_bar"] - sections[0]["start_bar"])
        if sections[-1]["label"] in ("outro", "break"):
            outro_bars = max(0, sections[-1]["end_bar"] - sections[-1]["start_bar"])
    blendable = (
        None
        if steady is None and grid_conf is None
        else (
            (grid_conf is None or grid_conf >= 0.62)
            and (steady is not False or (grid_conf or 0.0) >= 0.75)
        )
    )
    return {
        "bpm": _number(bpm, 2) if bpm else None,
        "key": policy.clean_text(row["override_camelot"] or row["camelot"], 8) or None,
        "energy": _number(row["energy"], 3),
        "lufs": _number(row["lufs"], 1),
        "constant_tempo": None if steady is None else bool(steady),
        "grid_confidence": grid_conf,
        "key_confidence": key_conf,
        "blendable": blendable,
        "intro_bars": intro_bars,
        "outro_bars": outro_bars,
        "sections": sections,
    }


def _select(workspace_id: str) -> Any:
    from selecta.engine_store.schema import analysis, song_overrides

    corrected = sa.and_(song_overrides.c.song_id == analysis.c.song_id,
                        song_overrides.c.workspace_id == workspace_id)
    return (
        sa.select(analysis.c.song_id, analysis.c.bpm, analysis.c.camelot, analysis.c.energy,
                  analysis.c.lufs, analysis.c.constant_tempo, analysis.c.grid_confidence,
                  analysis.c.key_confidence, analysis.c.sections,
                  song_overrides.c.bpm.label("override_bpm"),
                  song_overrides.c.camelot.label("override_camelot"))
        .select_from(analysis.outerjoin(song_overrides, corrected))
        .where(analysis.c.workspace_id == workspace_id)
        .order_by(analysis.c.song_id)
    )


def read_all(engine: Engine, workspace_id: str) -> dict[int, dict[str, Any]]:
    """Every measured song of the account by song id. None measured, or no engine store: {}."""
    from selecta.engine_store.schema import analysis

    found: dict[int, dict[str, Any]] = {}
    try:
        with transaction(engine, workspace_id) as conn:
            after = 0
            for _page in range(PAGES):
                rows = conn.execute(
                    _select(workspace_id).where(analysis.c.song_id > after).limit(PAGE)
                ).mappings().all()
                for row in rows:
                    found[int(row["song_id"])] = fact_of(row)
                if len(rows) < PAGE:
                    break
                after = int(rows[-1]["song_id"])
    except sa.exc.DBAPIError:
        log.warning("Cloud Lucy: measured facts could not be read; none are shown",
                    exc_info=True)
        return {}
    return found


def facts_for(conn: Connection, workspace_id: str,
              song_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    """The measured facts of these songs, inside the caller's transaction. Nothing measured,
    or no engine store: {}; the caller's transaction is never spoiled by the read."""
    from selecta.engine_store.schema import analysis

    wanted = sorted({int(one) for one in song_ids})
    found: dict[int, dict[str, Any]] = {}
    if not wanted:
        return found
    try:
        with conn.begin_nested():
            for start in range(0, len(wanted), BATCH):
                rows = conn.execute(
                    _select(workspace_id).where(
                        analysis.c.song_id.in_(wanted[start:start + BATCH]))
                ).mappings().all()
                for row in rows:
                    found[int(row["song_id"])] = fact_of(row)
    except sa.exc.DBAPIError:
        log.warning("Cloud Lucy: measured facts of a proposal could not be read",
                    exc_info=True)
        return {}
    return found


__all__ = ["fact_of", "facts_for", "read_all"]
