"""Every hand-off of a hosted mix, asked for in order (`hosted_render.mix_state`).

Each hand-off is asked for as the cloud library's player asks for one (`hosted_pairs.look`, with
the pair's context from `hosted_context.pair_context`), by the one rule both use
(`hosted_context.ask`): without `leave_after`, and again with it only when the answer starts
inside the previous seam (C1). What a hand-off is asked with depends only on the answers of the
hand-offs before it, never on which jobs happened to exist when the mix was asked, so the mix,
its playback and its export always ask for the same seams.

With `planner.mix_variety` (and `cloud.hosted_brain`) each hand-off is also asked with the mix so
far (C3): the moves before it (`used_moves`, the last `hosted_context.RECENT_MOVES` of
`recent_moves`; for an automatic hand-off, as the player's own `varietyBefore` counts them) and
each earlier transition as the technique ledger keeps it (`played`: its move, the techniques its
seam used, and the second of the mix it played at, with `at` for this one), which the worker
plans inside (`planner_core.finish.in_mix`). That context is part of the seam's key, so a
hand-off is asked for only once every hand-off before it has its answer (ready, failed or
refused); until then it waits its turn, queued with no job and marked `in_turn`, so the page
says what it waits for and the estimate counts the mix's transitions back to back
(`hosted_estimate.mix_estimate`, T-20261204-5237). Each second of the mix is counted from the
songs' own lengths, as if each played whole, so it is known before any seam is made.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from selecta import flags
from selecta.hosted_context import ask, pair_context

FLAG = "planner.mix_variety"
SETTLED = ("ready", "failed", "refused")
"""A hand-off's answer is in: what it played (or that it plays straight) is known."""


@dataclass
class Asked:
    """`seams_of`'s answer: each hand-off's entry, the jobs to make, the rendered seams to keep,
    and the planned moves of hand-offs waiting their turn (for the time left)."""

    seams: list[dict[str, Any]] = field(default_factory=list)
    wanted: list[tuple] = field(default_factory=list)
    rendered: list[dict[str, Any]] = field(default_factory=list)
    later: list[str | None] = field(default_factory=list)


def on(brain: Any) -> bool:
    """Whether the mix so far goes into each seam's context (module notes)."""
    return brain is not None and flags.on(FLAG)


def _cues(seam: dict[str, Any]):
    from selecta.hosted_render import _cues as cues_of

    return cues_of(seam["row"]) if seam.get("state") == "ready" and seam.get("row") else None


def _techniques(seam: dict[str, Any], move: str) -> list[str]:
    """What a ready seam used, as its worker recorded it (`engine_handlers._techniques`), else
    its move alone (a seam made before it was recorded)."""
    row = seam.get("row")
    settings = ((row["provenance"] or {}).get("settings") or {}) if row is not None else {}
    found = settings.get("techniques")
    if isinstance(found, list) and all(isinstance(name, str) for name in found) and found:
        return [str(name) for name in found][:16]
    return [move]


def _waiting(index: int, move: str | None) -> dict[str, Any]:
    return {
        "index": index,
        "planned_move": move,
        "state": "queued",
        "row": None,
        "seam_key": None,
        "move": None,
        "passed": None,
        "fell_back": None,
        "checks": None,
        "in_turn": True,
        "behind": True,
    }


def seams_of(
    engine,
    conn,
    workspace_id: str,
    songs: Sequence[dict[str, Any]],
    moves: Sequence[str | None],
    brain: Any,
    retry: bool,
    prefs: dict[tuple[str, str], Any],
) -> Asked:
    """Each hand-off of `songs` (module notes); `moves[i + 1]` is the move planned into song
    `i + 1`, None for the planner's own choice."""
    from selecta import hosted_pairs as pairs

    out = Asked()
    variety = on(brain)
    played: list[dict[str, Any]] = []
    used: dict[str, int] = {}
    recent: list[str] = []
    prev_end: float | None = None
    settled = True
    mix_seconds = 0.0
    for index in range(len(songs) - 1):
        a, b = songs[index], songs[index + 1]
        move = moves[index + 1]
        # where this song would end if it played whole: the second of the mix this hand-off is at
        mix_seconds += float(a.get("duration_s") or 0.0)
        if variety and not settled:
            out.seams.append(_waiting(index, move))
            out.later.append(move)
            continue
        # the pair's context as the player's own seam route builds it (hosted_context, C10)
        pair = (
            pair_context(
                engine,
                workspace_id,
                a["sha256"],
                b["sha256"],
                prefs=prefs.get((a["sha256"].lower(), b["sha256"].lower())),
                read_prefs=False,
            )
            if brain is not None
            else None
        )
        mix = (
            {
                "used_moves": dict(used),
                "recent_moves": list(recent),
                "played": list(played),
                "at": mix_seconds,
            }
            if variety
            else {}
        )

        def look(context, index=index, a=a, b=b, move=move):
            return pairs.look(
                conn, workspace_id, index, a, b, move, brain, retry, mix_context=context
            )

        if brain is None:
            # the older seams carry no context: the worker never reads one
            seam, want, made = look(None)
            found = [made] if made is not None else []
        else:
            seam, want, found = ask(look, pair, move=move, leave_after=prev_end, **mix)
        out.seams.append(seam)
        out.wanted += [want] if want is not None else []
        out.rendered += found
        if seam.get("state") == "waiting_for_analysis":
            out.later.append(move)
        cues = _cues(seam)
        prev_end = cues[1] if cues is not None else None
        chosen = (seam.get("move") if cues is not None else None) or move
        if seam.get("state") not in SETTLED:
            # a ready seam whose cues can't be read plays straight: its answer is in too
            settled = False
        if cues is not None and isinstance(chosen, str) and chosen:
            # a hand-off that plays straight (failed or refused) used no technique
            used[chosen] = used.get(chosen, 0) + 1
            recent.append(chosen)
            played.append(
                {"move": chosen, "techniques": _techniques(seam, chosen), "at": round(mix_seconds)}
            )
    return out


def settle_behind(seams: list[dict[str, Any]]) -> None:
    """After the jobs are made: a hand-off waiting its turn behind one the day's allowance
    refused is refused with it, since it would be too. The waiting mark goes."""
    refused = None
    for seam in seams:
        if seam.pop("behind", False) and refused is not None:
            seam.update(state="refused", why=refused)
        elif seam.get("state") == "refused" and refused is None:
            refused = seam.get("why")


__all__ = ["FLAG", "Asked", "on", "seams_of", "settle_behind"]
