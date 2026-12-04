"""What a member paid for already: a seam or an export made again only because the engine
changed is not charged again.

A seam's job is found by its input hash (`hosted_render.seam_hash`), which names the render
version, the pinned analysis version, the craft flags and the tone facts; an export's job by its
timeline (`workers.export_join.export_hash`), which names the export version and every part's
exact cut. So a version bump, a new craft flag or a song's new tone facts make a new job for a
mix the member already paid for. Here a first job is free when this workspace already has a
finished one that differs from it only in what the engine did:

- a seam (`seam_paid`): the same two songs (by content), the same move asked, and for a
  planner-core seam the same facts (`workers.engine_core.facts_of`) and the same context the
  member gave the pair (`seam_identity`). What the engine works out leaves the identity: the
  versions, the craft flags, the tone facts, and the parts of the mix context that follow from
  the seams around it (`ENGINE_CONTEXT`: `leave_after`, the earlier moves, `played`, `at`).
- an export (`export_paid`): the same ask (`ask_identity`: the songs by upload and the moves
  asked, which each new export job keeps in its input as `ask`). An export made before the ask
  was kept matches by the songs it played, in order (`played_identity`).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.work.schema import jobs

SEAM = "seam.render"
EXPORT = "export.render"
ASK = "ask"
"""The export job input's field naming what the member asked (`ask_identity`)."""
ENGINE_CONTEXT = frozenset({"leave_after", "used_moves", "recent_moves", "played", "at"})
"""Mix context the engine works out from the seams around a hand-off, not what the member said."""
SCAN = 200
"""The most finished jobs read for one question: newest first, far more than any one pair or mix
makes between version bumps."""


def _hash(body: Any) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def _sha(side: Any) -> str | None:
    found = side.get("source_sha256") if isinstance(side, Mapping) else None
    return str(found) if isinstance(found, str) and found else None


def seam_identity(input_ref: Mapping[str, Any]) -> str | None:
    """A seam job's input with what the engine decides left out (module notes), or None for an
    input that names no songs."""
    a, b = input_ref.get("a"), input_ref.get("b")
    a_sha, b_sha = _sha(a), _sha(b)
    if a_sha is None or b_sha is None:
        return None
    body: dict[str, Any] = {"a": a_sha.lower(), "b": b_sha.lower(), "style": input_ref.get("style")}
    if input_ref.get("brain"):
        from selecta.workers.engine_core import facts_of

        context = input_ref.get("mix_context")
        said = (
            {key: value for key, value in context.items() if key not in ENGINE_CONTEXT}
            if isinstance(context, Mapping)
            else {}
        )
        body.update(
            brain=str(input_ref["brain"]), facts=[facts_of(a), facts_of(b)], context=said or None
        )
    return _hash(body)


def seam_paid(conn: Connection, workspace_id: str, input_ref: Mapping[str, Any]) -> bool:
    """Whether this workspace already has a finished seam the member paid for that differs from
    this job's input only in what the engine did (module notes)."""
    want = seam_identity(input_ref)
    if want is None:
        return False
    a_sha, b_sha = _sha(input_ref.get("a")), _sha(input_ref.get("b"))
    found = conn.execute(
        sa.select(jobs.c.input_ref)
        .where(
            jobs.c.workspace_id == workspace_id,
            jobs.c.type == SEAM,
            jobs.c.state == "succeeded",
            jobs.c.input_ref[("a", "source_sha256")].as_string() == a_sha,
            jobs.c.input_ref[("b", "source_sha256")].as_string() == b_sha,
        )
        .order_by(jobs.c.created_at.desc())
        .limit(SCAN)
    ).scalars()
    return any(isinstance(ref, Mapping) and seam_identity(ref) == want for ref in found)


def ask_identity(order: Sequence[Mapping[str, Any]]) -> str:
    """What the member asked an export of: each song by its upload and the move asked into it
    (none for the first song, which nothing moves into)."""
    asked = []
    for number, item in enumerate(order):
        move = item.get("move") if number and isinstance(item.get("move"), str) else None
        asked.append([str(item.get("asset_id")), move])
    return _hash(asked)


def played_identity(timeline: Any) -> str | None:
    """The songs an export's timeline plays, in order, by file content: a song's later spans
    (`join: "edit"`, one song played as its edit) are the same song, and seams are left out,
    since which hand-offs were made is the engine's doing. None for a timeline it can't read."""
    if not isinstance(timeline, list):
        return None
    songs = [
        str(part.get("sha256"))
        for part in timeline
        if isinstance(part, Mapping) and part.get("kind") == "song" and part.get("join") != "edit"
    ]
    return _hash(songs) if len(songs) >= 2 else None


def export_paid(
    conn: Connection, workspace_id: str, ask: str, timeline: Sequence[Mapping[str, Any]]
) -> bool:
    """Whether this workspace already has a finished export of the same ask (module notes)."""
    played = played_identity(list(timeline))
    found = conn.execute(
        sa.select(jobs.c.input_ref)
        .where(
            jobs.c.workspace_id == workspace_id,
            jobs.c.type == EXPORT,
            jobs.c.state == "succeeded",
        )
        .order_by(jobs.c.created_at.desc())
        .limit(SCAN)
    ).scalars()
    for ref in found:
        if not isinstance(ref, Mapping):
            continue
        kept = ref.get(ASK)
        if isinstance(kept, str):
            if kept == ask:
                return True
        elif played is not None and played_identity(ref.get("timeline")) == played:
            return True
    return False


__all__ = [
    "ASK",
    "ENGINE_CONTEXT",
    "ask_identity",
    "export_paid",
    "played_identity",
    "seam_identity",
    "seam_paid",
]
