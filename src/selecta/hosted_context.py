"""The mix context of one hosted seam, however it is asked for (audit C10).

A seam made on the workers carries a mix context (`hosted_render._core_part`, hashed into its
input by `workers.engine_core.hash_part`): what the member said about the pair, and what the mix
around it asks of the planner. The player in the cloud library asks for one seam at a time
(`hosted_pairs.pair_state`, `POST /api/hosted/seams`); a hosted mix and its export ask for every
seam of the mix at once (`hosted_render.mix_state`, `hosted_mix_seams`). Before, each built its
own context: the pair route added the shared bars of a pair whose chords the member said line up
(`hosted_brain.studio_context`, `cloud.key_moved_blend`) and the mix did not, so the same pair
in the same place made a different seam for the export than the one the player played. Both now
build it here:

- `pair_context`: what belongs to the pair (the shared bars, then the member's verdicts and
  answers, `hosted_brain.pair_preferences`, which win where both speak);
- `seam_context`: that, plus the mix around it: earlier moves for an automatic hand-off
  (`used_moves`, and the last `RECENT_MOVES` of `recent_moves`), the transitions so far as the
  technique ledger keeps them (`played`, with the second of the mix this one plays at, `at`) and,
  when the mix needs it, the second the seam out of A may not start before (`leave_after`, the
  previous seam's `b_source_end`). None when nothing is said, so a seam with no context keeps its
  hash.

`ask` is the one rule both use for `leave_after` (C1): a seam is asked for without it, and only
when its answer starts inside the previous seam is it asked again with `leave_after` set to that
seam's `b_source_end`. The answer depends only on the seams' own answers, never on which job
happened to exist when the mix was asked, so playback and its export ask for the same seam.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from selecta import flags, hosted_brain
from selecta.planner_core.techniques import RECENT_WINDOW

RECENT_MOVES = RECENT_WINDOW
"""The earlier moves an automatic hand-off hears about, newest last (web/src/cloud/cloudSeams.ts):
the technique ledger's window (`techniques.RECENT_WINDOW`), so its spacing rules see far enough
back (a flashy move needs six transitions before it free of another)."""
TONE_FLAG = "render.tone_match"


def pair_context(engine, workspace_id: str, a_sha256: str, b_sha256: str, *,
                 prefs: Mapping[str, Any] | None = None, read_prefs: bool = True
                 ) -> dict[str, Any]:
    """What the member said about the pair A to B: the bars they share when their chords line
    up, then their verdicts and answers (`prefs`, read here unless given or `read_prefs` is
    off). Empty when nothing is said."""
    context: dict[str, Any] = dict(
        hosted_brain.studio_context(engine, workspace_id, a_sha256, b_sha256) or {}
    )
    if prefs is None and read_prefs:
        pair = (a_sha256.lower(), b_sha256.lower())
        prefs = hosted_brain.pair_preferences(engine, workspace_id, [pair]).get(pair)
    context.update(prefs or {})
    return context


def seam_context(pair: Mapping[str, Any] | None, *, move: str | None,
                 used_moves: Mapping[str, int] | None = None,
                 recent_moves: Sequence[str] | None = None,
                 leave_after: float | None = None,
                 played: Sequence[Mapping[str, Any]] | None = None,
                 at: float | None = None) -> dict[str, Any] | None:
    """The seam's whole mix context (module notes): the pair's, the earlier moves when the
    hand-off's move is the planner's to choose, the transitions so far (`played`, each
    `{"move", "techniques", "at"}`, and `at`) for the finishing passes' spacing
    (`planner_core.finish.in_mix`), and `leave_after` when given. None when empty."""
    context = dict(pair or {})
    if move is None and used_moves:
        context["used_moves"] = dict(used_moves)
    if move is None and recent_moves:
        context["recent_moves"] = list(recent_moves)[-RECENT_MOVES:]
    if played:
        context["played"] = [dict(one) for one in played][-RECENT_MOVES:]
    if at is not None and played:
        context["at"] = round(float(at))
    if leave_after is not None:
        context["leave_after"] = round(float(leave_after), 4)
    return context or None


def tone_part(a: Mapping[str, Any], b: Mapping[str, Any]) -> str:
    """With `render.tone_match` on, which bar features each song's analysis holds (its features
    revision, `config.FEATURES_REVISION`; 2 brought the tone bars), as `"<a>.<b>"`, so a seam made
    before a song's tone facts arrived, with no tone correction, gets a different key from one made
    after (`workers.engine_core.hash_part`). Empty with the flag off: every key stays as it was."""
    if not flags.on(TONE_FLAG):
        return ""
    return f"{int(a.get('features') or 1)}.{int(b.get('features') or 1)}"


def starts_inside(seam: Mapping[str, Any], leave_after: float | None) -> bool:
    """Whether a ready seam leaves A before `leave_after` (the previous seam's `b_source_end`):
    it starts inside the previous seam, so the two would overlap (C1)."""
    if leave_after is None or seam.get("state") != "ready" or seam.get("row") is None:
        return False
    from selecta.hosted_render import _cues

    cues = _cues(seam["row"])
    return cues is not None and cues[0] < float(leave_after)


Look = Callable[[dict[str, Any] | None], tuple[dict, Any, Any]]
"""`hosted_pairs.look` for one hand-off, given its mix context: (entry, job wanted, rendered)."""


def ask(look: Look, pair: Mapping[str, Any] | None, *, move: str | None,
        leave_after: float | None = None, **mix: Any) -> tuple[dict, Any, list]:
    """One hand-off by the shared rule (module notes): asked with `mix` (`seam_context`'s
    `used_moves`, `recent_moves`, `played`, `at`) and no `leave_after`; asked again with
    `leave_after` only when that answer is ready and starts before it. Returns (entry, the job
    wanted or None, every rendered seam found, for `hosted_pairs.keep_in_store`)."""
    seam, want, made = look(seam_context(pair, move=move, **mix))
    found = [made] if made is not None else []
    if not starts_inside(seam, leave_after):
        return seam, want, found
    seam, want, made = look(seam_context(pair, move=move, leave_after=leave_after, **mix))
    return seam, want, [*found, *([made] if made is not None else [])]


__all__ = ["RECENT_MOVES", "ask", "pair_context", "seam_context", "starts_inside", "tone_part"]
