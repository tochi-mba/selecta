"""How every sound-changing flag stood when the seams already cached were made.

`moves.craft_salt` keys a seam by the flags that differ from this record, not from today's
defaults: when a craft's default is turned on (say `render.tone_match`), every seam made from then
on gets a new key, so a seam cached before, without the craft, is never served as if it had it.
Seams made with every flag as recorded here keep the keys they always had.

A new flag in `moves.RENDER_AREA` must be added here with the state that sounds like the seams
made before it existed (usually False for a new craft, True for a kill switch over a move that
already played); `tests/test_dj_craft_foundation.py` fails until it is. Change a recorded state
only together with a change that re-renders every seam anyway (`seam_kinds.RENDER_VERSION`).
"""

from __future__ import annotations

from types import MappingProxyType

SEAM_BASELINE = MappingProxyType(
    {
        "analysis.drops": True,
        "analysis.phrases": True,
        "analysis.vocal_sense": True,
        # seams cached before it read a shaped exit's level from its thinned bars
        "audit.entry_before_shaping": False,
        "move.acapella_out": False,
        "move.backspin": False,
        "move.bass_swap_blend": True,
        "move.call_and_response": True,
        "move.delay_throw": True,
        "move.double_drop": True,
        "move.drop_swap": True,
        "move.echo_out": True,
        "move.filter_sweep": True,
        "move.hp_tension_cut": True,
        "move.intertwined_stems": True,
        "move.loop_roll_build": True,
        "move.loop_room": True,
        "move.mashup": False,
        "move.phrase_roll": True,
        "move.reverb_wash": True,
        "move.reverse_reverb": False,
        "move.strip_and_land": True,
        "move.tempo_bridge": True,
        "move.tempo_ramp": True,
        "move.vinyl_brake": True,
        "move.vocal_ride": True,
        "move.word_blend": True,
        "move.word_cut": True,
        "planner.arrival": True,
        "planner.auto_stems": True,
        "planner.breakdown_swap": True,
        "planner.calibrated_gates": False,
        "planner.drop_lift": False,
        "planner.energy_intent": True,
        "planner.mix_variety": False,
        "planner.moments": True,
        "planner.motivated_punctuation": True,
        "planner.move_shaping": True,
        "planner.phrase_offsets": True,
        "planner.rhythm_fit": True,
        "planner.smart_routing": True,
        "planner.style_trajectory": True,
        "planner.true_key": True,
        "render.device_stretch": False,
        # Studio and intertwined clips cached before it held their ends with the limiter
        "render.limit_span_everywhere": False,
        "render.low_duck": False,
        "render.one_engine": True,
        # a nudge searched 20 ms each way before it reached 45 (T-20261204-d98f)
        "render.pocket_reach": False,
        "render.repair": True,
        "render.tone_match": False,
        "stems": True,
        "vary.acapella_out": False,
        "vary.backspin": False,
        "vary.bass_swap_blend": False,
        "vary.delay_throw": False,
        "vary.drop_swap": False,
        "vary.echo_out": False,
        "vary.filter_sweep": False,
        "vary.hp_tension_cut": False,
        "vary.loop_roll_build": False,
        "vary.low_duck": False,
        "vary.reverb_wash": False,
        "vary.reverse_reverb": False,
        "vary.tone_match": False,
        "vary.vinyl_brake": False,
    }
)
