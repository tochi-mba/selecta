"""The playing song's measured tempo, in the room's pulse (T-20261125-3a03, flag
`rooms.feed_tempo`).

The playing marks on the big screen and the guest page stood still because the feed carried
no tempo, and ADR-0477 rule 4 lets only measured music move. With the flag on for the host,
the pulse says `beat`: the playing song's tempo as analysis measured it (or as the host
corrected it), and when the play started on the server's clock. Only a confident, steady
tempo is said; a song with a wandering or unsure grid says nothing and the marks stay still.

The pages pulse their bars at that tempo, at most three times a second (a fast song pulses on
every other beat), anchored to the play's start, and never under reduced motion. Analysis on
the server keeps no first-beat time, so the bars follow the song's tempo rather than its exact
beat; the speaker publishing its beat phase is follow-up work in the engine (filed in docs/todo).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

FLAG = "rooms.feed_tempo"
MIN_GRID_CONFIDENCE = 0.5
LOWEST_BPM, HIGHEST_BPM = 40.0, 250.0


def measured_bpm(conn: Connection, workspace_id: str, song_id: int) -> float | None:
    """The song's tempo when it is worth moving to: the host's correction, else a steady grid
    analysis was confident in. None otherwise."""
    from selecta.engine_store.schema import analysis, song_overrides

    corrected = conn.execute(
        sa.select(song_overrides.c.bpm).where(
            song_overrides.c.workspace_id == workspace_id, song_overrides.c.song_id == song_id
        )
    ).scalar()
    if corrected and LOWEST_BPM <= float(corrected) <= HIGHEST_BPM:
        return round(float(corrected), 2)
    row = conn.execute(
        sa.select(analysis.c.bpm, analysis.c.constant_tempo, analysis.c.grid_confidence).where(
            analysis.c.workspace_id == workspace_id, analysis.c.song_id == song_id
        )
    ).first()
    if row is None or not row.bpm or not row.constant_tempo:
        return None
    if row.grid_confidence is not None and row.grid_confidence < MIN_GRID_CONFIDENCE:
        return None
    bpm = float(row.bpm)
    return round(bpm, 2) if LOWEST_BPM <= bpm <= HIGHEST_BPM else None


def extra(decided: Callable[[str], Mapping[str, bool]]):
    """The pulse's `beat` while the flag is on for the host and a song is playing."""

    def add(conn: Connection, room: Any, pulse: Any) -> Mapping[str, Any]:
        play = pulse.play
        if play is None or pulse.paused or not pulse.live:
            return {}
        if not decided(room.workspace_id).get(FLAG, False):
            return {}
        bpm = measured_bpm(conn, room.workspace_id, play.song_id)
        if bpm is None:
            return {}
        return {"beat": {"bpm": bpm, "since": play.started_at}}

    return add


__all__ = ["FLAG", "extra", "measured_bpm"]
