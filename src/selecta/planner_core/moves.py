"""Which moves and senses this build has turned on. Flag reads only, so every studio agrees."""

from __future__ import annotations

import functools
import hashlib
import json
from collections.abc import Mapping

from selecta import flags
from selecta.planner_core.seam_baseline import SEAM_BASELINE

STUDIO_SESSION = "studio_session"

# The flag each move answers to. "auto" has none: letting Selecta pick is always possible, since
# a cut is core and can't be turned off.
MOVE_FLAGS = {
    "cut_on_one": "move.cut",
    "bass_swap_blend": "move.bass_swap_blend",
    "vocal_ride": "move.vocal_ride",
    "filter_sweep": "move.filter_sweep",
    "tempo_ramp": "move.tempo_ramp",
    "tempo_bridge": "move.tempo_bridge",
    "loop_room": "move.loop_room",
    "echo_out": "move.echo_out",
    "delay_throw": "move.delay_throw",
    "reverb_wash": "move.reverb_wash",
    "drop_swap": "move.drop_swap",
    "hp_tension_cut": "move.hp_tension_cut",
    "vinyl_brake": "move.vinyl_brake",
    "loop_roll_build": "move.loop_roll_build",
    "double_drop": "move.double_drop",
    "word_cut": "move.word_cut",
    "word_blend": "move.word_blend",
    "phrase_roll": "move.phrase_roll",
    "word_exchange": "move.call_and_response",
    "stem_arrange": "move.strip_and_land",
    "stem_intertwine": "move.intertwined_stems",
    "mashup": "move.mashup",
    "acapella_out": "move.acapella_out",
    "backspin": "move.backspin",
    "reverse_reverb": "move.reverse_reverb",
    "stem_studio": "stem_studio",
    STUDIO_SESSION: "stem_studio",
}


def move_on(move: str) -> bool:
    """Whether this build can make the move. One that isn't a move at all is left for whatever
    checks names to refuse."""
    flag = MOVE_FLAGS.get(move)
    return flag is None or flags.on(flag)


def sense_on() -> bool:
    """Whether a studio may listen to separated voices for singing, so a song without lyrics can
    still earn a long blend. The listening itself happens in the studio."""
    return flags.on("analysis.vocal_sense") and flags.on("stems")


RENDER_AREA = "Transitions"
"""The flag area whose flags change what a seam sounds like: its moves, the planner's choices and
the renderer's crafts (flags/moves.json)."""
NOT_RENDERING = frozenset({"render.spare_time", "planner.song_edits"})
"""Transitions flags that change when work is done or which stretches of a song play, never
what a seam sounds like: song edits play between seams and never touch one."""


@functools.cache
def render_flags() -> tuple[str, ...]:
    """Every flag that changes what a seam sounds like (`RENDER_AREA`), core flags and the
    cloud-only ones aside: a cloud flag's state is the account's grant rather than a craft, and the
    seam job carries its own mark for those (stems, the key move)."""
    return tuple(
        flag.id
        for flag in flags.registry().values()
        if flag.area == RENDER_AREA
        and not flag.core
        and not flag.id.startswith("cloud.")
        and flag.id not in NOT_RENDERING
    )


@functools.cache
def _baseline() -> Mapping[str, bool]:
    """Each sound-changing flag's state when the cached seams were made (`SEAM_BASELINE`); a flag
    missing from that record falls back to its shipped default (a test keeps the record whole)."""
    states = flags.resolve("")
    return {flag_id: SEAM_BASELINE.get(flag_id, states[flag_id].on) for flag_id in render_flags()}


_salt_memo: tuple[object, object, str] | None = None


def craft_salt() -> str:
    """A digest of every flag that changes what a seam sounds like and is not as it stood when
    the cached seams were made (`seam_baseline.SEAM_BASELINE`; C7 in
    docs/research/engine-audit-2026-12.md), or "" when every one is. Seam keys add it only when
    it isn't empty (`seam_kinds.SeamRequest`, `workers.engine_core.hash_part`), so a seam made
    with the recorded flags keeps its key and its audio, and one made with a craft turned on or a
    move turned off is never served for the other, even after that craft's default is turned on.
    """
    global _salt_memo
    states, answers = flags.effective(), flags.bound_answers()
    memo = _salt_memo
    if memo is not None and memo[0] is states and memo[1] is answers:
        return memo[2]
    defaults = _baseline()
    changed = {
        flag_id: on for flag_id in render_flags() if (on := flags.on(flag_id)) != defaults[flag_id]
    }
    salt = (
        hashlib.sha256(json.dumps(changed, sort_keys=True).encode()).hexdigest()[:16]
        if changed
        else ""
    )
    _salt_memo = (states, answers, salt)
    return salt
