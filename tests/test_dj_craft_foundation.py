"""The DJ craft foundation (feat/dj-craft): eight flags off by default, the recipe registry and its
finishing pass, the technique ledger, the strict script readers, the effects an engine refuses,
and the craft salt on seam keys. Pure: scripts come from the device-render fixtures and no audio
is read, so every test here is quick.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from selecta import flags
from selecta.planner_core import moves, techniques
from selecta.planner_core.finish import PASSES, finish, finished, in_mix, mix
from selecta.planner_core.move_fit import _variety_delta
from selecta.planner_core.moves import craft_salt, render_flags
from selecta.planner_core.recipes import all_recipes
from selecta.planner_core.seam_baseline import SEAM_BASELINE
from selecta.render import script_json
from selecta.render.cache_key import canonical_script
from selecta.render.engine import lacking, render
from selecta.render.script import EFFECTS, Curve, LowDuck, needs, product, require
from selecta.seam_kinds import CannotRender
from selecta.workers import engine_core

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "web" / "src" / "dsp" / "golden" / "device-render"
VARY_ON = tuple(
    f"vary.{move}"
    for move in (
        "acapella_out",
        "backspin",
        "bass_swap_blend",
        "delay_throw",
        "drop_swap",
        "echo_out",
        "filter_sweep",
        "hp_tension_cut",
        "loop_roll_build",
        "low_duck",
        "reverb_wash",
        "reverse_reverb",
        "tone_match",
        "vinyl_brake",
    )
)
"""Turned on after the owner's reels move-variations-1 (every clip good) and -2 (2026-12-04)."""
VARY = VARY_ON
CRAFT = (
    "move.mashup",
    "move.acapella_out",
    "move.backspin",
    "move.reverse_reverb",
    "planner.song_edits",
    "render.low_duck",
    "planner.drop_lift",
    "render.tone_match",
    *VARY,
)
NEW_MOVES = ("mashup", "acapella_out", "backspin", "reverse_reverb")
SHIPPED_ON = (
    "move.acapella_out",
    "move.backspin",
    "move.reverse_reverb",
    "render.low_duck",
    "render.tone_match",
    *VARY_ON,
)
"""Turned on by default after the owner's listening reels (dj-craft-1 and -2, 2026-12-04): each was
rated good every time it played (the backspin once its gap was closed)."""


AUDIT_ON = ("audit.entry_before_shaping",)
"""Turned on by default with measured evidence after the cached seams were made: the entry level
read before a shaped exit (T-20261204-ce7f), which changes which seams pass, so it keys them."""


MEASURED_ON = (
    "render.device_stretch", "render.limit_span_everywhere", "render.pocket_reach",
    "planner.mix_variety", "planner.drop_lift",
)
"""Turned on by default on 6 Dec 2026 with measured evidence in each flag's about (the planner
pair after T-20261204-5237), after the cached seams were made, so they key new seams too."""


AS_RECORDED = dict(SEAM_BASELINE)
"""Every sound-changing flag as the cached seams were made: the crafts above all off."""
assert all(AS_RECORDED[flag] is False for flag in (*SHIPPED_ON, *AUDIT_ON, *MEASURED_ON))


def _recorded(answers: dict[str, bool]):
    """`flags.bound` on top of `AS_RECORDED` (a `bound` block replaces any around it)."""
    return flags.bound({**AS_RECORDED, **answers})


@pytest.fixture
def as_recorded():
    """Every craft flag as the cached seams were made, and as the foundation shipped: all off."""
    with flags.bound(AS_RECORDED):
        yield


def _script(name: str = "blend-8"):
    data = json.loads((FIXTURES / f"{name}.json").read_text("utf-8"))["script"]
    return script_json.from_dict(copy.deepcopy(data)), data


def _duck() -> LowDuck:
    return LowDuck(start=1.0, end=9.0, hits=(1.0, 1.5, 2.0), ramp=0.5, release=0.12)


def test_the_craft_flags_ship_as_the_listening_left_them():
    shipped = flags.resolve("")
    for flag_id in CRAFT:
        assert shipped[flag_id].on is (flag_id in (*SHIPPED_ON, *MEASURED_ON)), flag_id


def test_all_recipes_leaves_out_moves_turned_off_but_always_keeps_the_cut(as_recorded):
    names = set(all_recipes())
    assert "cut_on_one" in names
    assert not names & set(NEW_MOVES)
    assert all_recipes() == all_recipes()
    with flags.bound({"move.cut": False, "move.echo_out": False}):
        off = set(all_recipes())
    assert "cut_on_one" in off
    assert "echo_out" not in off


def test_the_new_moves_are_offered_only_with_their_flags_on():
    with flags.bound({f"move.{name}": True for name in NEW_MOVES}):
        found = all_recipes()
    for name in NEW_MOVES:
        assert name in found, name
    assert found["mashup"].beatmatched and found["mashup"].lengths == (16, 32)
    assert not found["backspin"].beatmatched
    assert not found["reverse_reverb"].beatmatched


def test_every_recipe_is_finished_once():
    for name, recipe in all_recipes().items():
        assert getattr(recipe.make, "_finishes", False), name
        assert finished(recipe.make) is recipe.make, name


def test_finishing_changes_nothing_with_the_craft_flags_off(as_recorded):
    script, data = _script()
    assert [flag for flag, _ in PASSES] == [
        "render.tone_match",
        "planner.drop_lift",
        "render.low_duck",
        "audit.entry_before_shaping",
    ]
    assert finish(None, None, None) is None
    assert finish(script, None, None) is script
    assert script_json.to_dict(script) == data


def test_a_planning_loop_tells_the_passes_the_mix_so_far():
    assert mix().recent == () and mix().now is None
    with in_mix(["vinyl_brake"], now=600.0) as found:
        assert mix() is found
        assert mix().recent == ("vinyl_brake",) and mix().now == 600.0
    assert mix().recent == ()


def test_curves_multiply_exactly_at_every_point_and_jump():
    fall = Curve([(0.0, 1.0), (2.0, 0.0)])
    jump = Curve([(1.0, 1.0), (1.0, 0.5), (3.0, 0.5)])
    both = product(fall, jump)
    assert list(zip(both.times.tolist(), both.values.tolist(), strict=True)) == [
        (0.0, 1.0),
        (1.0, 0.5),
        (1.0, 0.25),
        (2.0, 0.0),
        (3.0, 0.0),
    ]
    assert product().is_constant(1.0)
    alone = product(fall)
    assert alone is not fall and alone.values.tolist() == fall.values.tolist()


def test_a_low_duck_is_written_only_when_set_and_reads_back_the_same():
    script, data = _script()
    assert "low_duck" not in data["a"] and "low_duck" not in data["b"]
    script.a.low_duck = _duck()
    written = script_json.to_dict(script)
    assert written["a"]["low_duck"]["hits"] == [1.0, 1.5, 2.0]
    assert "low_duck" not in written["b"]
    back = script_json.from_dict(written)
    assert back.a.low_duck == script.a.low_duck
    assert back.b.low_duck is None
    odd = copy.deepcopy(written)
    odd["a"]["low_duck"]["sparkle"] = 1.0
    with pytest.raises(script_json.ScriptJsonError):
        script_json.from_dict(odd)
    short = copy.deepcopy(written)
    del short["a"]["low_duck"]["hits"]
    with pytest.raises(script_json.ScriptJsonError):
        script_json.from_dict(short)


def test_the_reader_refuses_a_part_key_or_an_effect_it_does_not_know():
    script, data = _script()
    odd = copy.deepcopy(data)
    odd["b"]["sparkle"] = 1.0
    with pytest.raises(script_json.ScriptJsonError):
        script_json.from_dict(odd)
    written = script_json.to_dict(require(script, "backspin"))
    assert script_json.from_dict(copy.deepcopy(written)).meta["requires"] == ["backspin"]
    unknown = json.loads(json.dumps(written).replace('"backspin"', '"time_travel"'))
    with pytest.raises(script_json.ScriptJsonError):
        script_json.from_dict(unknown)


def test_the_seam_key_reads_effects_and_ducks_only_when_a_script_has_them():
    script, _ = _script()
    plain = canonical_script(script)
    assert "fx" not in plain
    assert "low_duck" not in plain["a"] and "low_duck" not in plain["b"]
    script.meta["fx"] = {}
    assert canonical_script(script) == plain
    script.meta["fx"] = {"backspin": {"beats": 2.0}}
    with_fx = canonical_script(script)
    assert "fx" in with_fx and with_fx != plain
    del script.meta["fx"]
    script.b.low_duck = _duck()
    ducked = canonical_script(script)
    assert "low_duck" in ducked["b"] and ducked != plain


def test_an_engine_refuses_an_effect_it_cannot_play_before_reading_audio():
    script, _ = _script()
    assert needs(script) == frozenset() and lacking(script) == frozenset()
    with pytest.raises(ValueError):
        require(script, "time_travel")
    assert EFFECTS >= {"key_move", "low_duck", "vinyl_brake", "backspin", "reverse_reverb"}
    require(script, "backspin")
    assert lacking(script) == frozenset()  # the spins lane (L6) plays both spins
    brake, _ = _script()
    brake.meta["vinyl_brake"] = {"beats": 2}
    assert needs(brake) == frozenset({"vinyl_brake"}) and lacking(brake) == frozenset()
    ducked, _ = _script()
    ducked.a.low_duck = _duck()
    assert lacking(ducked) == frozenset()  # the duck lane (L3) plays A's duck
    ducked.b.low_duck = _duck()
    assert lacking(ducked) == frozenset({"low_duck"})  # only A ducks, under B's kicks
    with pytest.raises(CannotRender, match="the bass ducking"):
        render(ducked, resolver=object())  # never asked for audio


def test_turning_a_craft_on_by_default_gives_its_seams_new_keys():
    assert craft_salt() != ""


def test_seam_keys_follow_the_recorded_flags_not_todays_defaults(monkeypatch, as_recorded):
    # Every sound-changing flag says how it stood when the cached seams were made, so turning a
    # craft's default on later still gives its seams new keys (tone match, the duck, the lift).
    assert set(SEAM_BASELINE) == set(render_flags())
    for craft in ("render.tone_match", "render.low_duck", "planner.drop_lift", "move.mashup"):
        assert SEAM_BASELINE[craft] is False
    recorded = dict(SEAM_BASELINE)
    recorded["move.echo_out"] = False  # as if echo out had been off when the cache was made
    monkeypatch.setattr(moves, "SEAM_BASELINE", recorded)
    monkeypatch.setattr(moves, "_salt_memo", None)
    moves._baseline.cache_clear()
    try:
        assert craft_salt() != ""  # today's default (on) differs from the record
    finally:
        monkeypatch.undo()
        moves._baseline.cache_clear()
    assert craft_salt() == ""


def test_the_ledger_spaces_flashy_and_signature_moves():
    plain = ["bass_swap_blend"] * 6
    assert techniques.allowed("backspin", plain)
    assert not techniques.allowed("backspin", ["bass_swap_blend"] * 5 + ["vinyl_brake"])
    assert techniques.allowed("backspin", ["vinyl_brake", *plain])
    assert techniques.breaks("reverse_reverb", ["reverse_reverb", "cut_on_one"]) == (
        "the same move played in the last 3 transitions",
    )
    assert techniques.allowed("bass_swap_blend", ["bass_swap_blend"] * 3)
    mashed = [techniques.Played(("mashup",), at=0.0), *plain]
    assert techniques.breaks("mashup", mashed, now=900.0) == ("it played about 15 minutes ago",)
    assert techniques.allowed("mashup", mashed, now=1300.0)
    # with no clock, each transition counts as a typical song's time: 7 back is under an hour
    assert not techniques.allowed("backspin", ["backspin", *plain])
    assert techniques.penalty("backspin", ["bass_swap_blend"] * 5 + ["vinyl_brake"]) == (
        techniques.PENALTY
    )
    assert techniques.flashy_share(["backspin", "cut_on_one"]) == 0.5
    slammed = techniques.played("bass_swap_blend", {"techniques": ["kill_slam"]})
    assert slammed.techniques == ("bass_swap_blend", techniques.KILL_SLAM)
    assert not techniques.allowed("vinyl_brake", [slammed])


def test_the_planner_scores_a_move_down_for_each_ledger_rule_it_breaks():
    calm = _variety_delta("vinyl_brake", {}, ["echo_out"])
    after_a_trick = _variety_delta("vinyl_brake", {}, ["backspin"])
    assert calm - after_a_trick == pytest.approx(techniques.PENALTY)


def test_seam_keys_change_only_when_a_sound_changing_flag_is_not_as_shipped(as_recorded):
    assert craft_salt() == ""
    assert "craft" not in engine_core.hash_part({}, {})
    listed = render_flags()
    assert "render.low_duck" in listed and "move.mashup" in listed
    assert "render.spare_time" not in listed and "planner.song_edits" not in listed
    assert not any(flag_id.startswith("cloud.") for flag_id in listed)
    with _recorded({"render.low_duck": True}):
        salt = craft_salt()
        assert len(salt) == 16
        assert engine_core.hash_part({}, {})["craft"] == salt
        assert "craft" not in engine_core.hash_part({}, {}, craft="")
    with _recorded({"move.echo_out": False}):
        assert craft_salt() not in ("", salt)
    spare = flags.resolve("")["render.spare_time"].on
    with _recorded({"render.spare_time": not spare}):
        assert craft_salt() == ""
    with _recorded({"planner.song_edits": True}):
        assert craft_salt() == ""  # edits play between seams, never inside one
    assert craft_salt() == ""
