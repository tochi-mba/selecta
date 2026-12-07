"""The kick-keyed low duck (`render.low_duck`, lane L3 of docs/research/dj-craft-2.md): the
planner's pass (`planner_core.low_duck`), the wider swap shaping gives it, and how the engine plays
it (`render.duck`, `render.engine`). Synthetic songs only; the parity with the browser renderer is
held by the device-render golden cases `low-duck` and `low-duck-swap` (tools/golden_cases/duck.py).
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from selecta import flags
from selecta.analysis.song import Cue, SongInfo
from selecta.config import SAMPLE_RATE
from selecta.planner_core import low_duck
from selecta.planner_core.finish import finish
from selecta.planner_core.recipes.blend import bass_swap_blend
from selecta.planner_core.recipes.exits import cut_on_one
from selecta.planner_core.shaping import shape_for
from selecta.render import duck, engine, script_json
from selecta.render.cache_key import canonical_script
from selecta.render.script import LOW_DUCK_MOST_DB, Curve, LowDuck, Warp

ROOT = Path(__file__).resolve().parents[1]
FOUR_KICKS = [0.0, 1.0, 2.0, 3.0]
BROKEN_KICKS = [0.0, 1.5, 2.0]


def _pattern(bars: int, kicks: list[float]) -> np.ndarray:
    row = np.zeros(32, dtype=np.float32)
    for beat in kicks:
        row[int(round(beat * 4))] = 1.0
    row[16::2] = 1.0  # hats on the eighths
    return np.tile(row, (bars, 1))


def _song(song_id: int, bpm: float = 124.0, start: float = 0.1, kicks=FOUR_KICKS) -> SongInfo:
    period = 60.0 / bpm
    bars = 26
    beats = start + period * np.arange(bars * 4)
    return SongInfo(
        id=song_id,
        path=f"synthetic/{song_id}.wav",
        artist="Synthetic",
        title=f"song {song_id}",
        genre=None,
        family="dance",
        duration=float(beats[-1] + period),
        bpm=bpm,
        beats=beats,
        bar_starts=np.arange(0, bars * 4, 4),
        beats_per_bar=4,
        constant_tempo=True,
        grid_confidence=1.0,
        sections=[],
        camelot="8A",
        key_confidence=0.5,
        lufs=-14.0,
        peak_db=-3.0,
        energy=0.5,
        energy_bars=np.full(bars, 0.5),
        low_share_bars=np.full(bars, 0.3),
        pattern_bars=None if kicks is None else _pattern(bars, kicks),
    )


def _cue(song: SongInfo, bar: int) -> Cue:
    return Cue(bar, song.bar_time(bar), "phrase", 0.9, 4)


def _blend(a: SongInfo, b: SongInfo, bars: int = 8, duck_on: bool = True):
    with flags.bound({"render.low_duck": duck_on}):
        made = bass_swap_blend(a, b, _cue(a, 20), _cue(b, 4), bars=bars)
        return finish(made, a, b)


# --- The planner ---------------------------------------------------------------------------------


def test_kicks_come_from_the_drum_pattern_and_are_never_guessed():
    b = _song(2, start=0.3, kicks=BROKEN_KICKS)
    bar = b.bar_time(4)
    found = low_duck.kicks(b, bar, bar + 4 * b.period - 1e-3)
    assert found == pytest.approx([bar, bar + 1.5 * b.period, bar + 2.0 * b.period])
    assert low_duck.kicks(_song(3, kicks=None), bar, bar + 4 * b.period) == []


def test_the_swap_widens_to_a_bar_or_two_only_with_room_and_a_kick_pattern():
    a, b = _song(1), _song(2, start=0.3, kicks=BROKEN_KICKS)
    entry = _cue(b, 4)
    assert low_duck.swap_beats(a, b, entry, 8, 1.0) == 4.0
    assert low_duck.swap_beats(a, b, entry, 16, 2.0) == 8.0
    assert low_duck.swap_beats(a, b, entry, 4, 1.0) == 1.0
    assert low_duck.swap_beats(a, b, entry, 16, 12.0) == 12.0
    assert low_duck.swap_beats(a, _song(3, kicks=None), entry, 16, 1.0) == 1.0


def test_shaping_widens_the_swap_only_with_the_duck_on():
    a, b = _song(1), _song(2, start=0.3, kicks=BROKEN_KICKS)
    shaped = {}
    for on in (False, True):
        with flags.bound({"render.low_duck": on}):
            shaped[on] = shape_for(a, b, _cue(a, 20), _cue(b, 4), 16, "bass_swap_blend")
    assert shaped[True].swap_beats == 8.0
    assert shaped[False].swap_beats < 8.0
    assert dataclasses.replace(shaped[True], swap_beats=shaped[False].swap_beats) == shaped[False]


def test_a_blend_ducks_a_under_b_over_the_bar_both_low_ends_share():
    a, b = _song(1), _song(2, start=0.3, kicks=BROKEN_KICKS)
    plain = _blend(a, b, duck_on=False)
    assert plain.a.low_duck is None and "requires" not in plain.meta
    script = _blend(a, b)
    found = script.a.low_duck
    assert found is not None and script.b.low_duck is None
    bar = 4 * b.period
    swap = script.meta["swap"]
    assert (found.start, found.end) == pytest.approx((swap - bar / 2, swap + bar / 2))
    assert found.ramp == pytest.approx(bar / 2) and found.release == pytest.approx(bar / 16)
    assert found.depth_db == 3.5 and found.hold == 0.045 and found.lead == 0.002
    # kicks and the swap are seconds of song B, on B's grid
    assert found.swap == pytest.approx(float(script.b.warp.source_at(swap)), abs=1e-6)
    assert float(np.min(np.abs(b.bar_times - found.swap))) < 1e-5
    lo, hi = (float(script.b.warp.source_at(t)) for t in (found.start, found.end))
    assert found.hits == pytest.approx(low_duck.kicks(b, lo, hi), abs=1e-6)
    assert len(found.hits) >= 2
    assert script.meta["requires"] == ["low_duck"]
    assert script.meta["techniques"] == ["low_duck"]


def test_nothing_is_ducked_where_the_low_ends_never_share_or_b_has_no_kicks():
    a, b = _song(1), _song(2, start=0.3, kicks=BROKEN_KICKS)
    with flags.bound({"render.low_duck": True}):
        cut = finish(cut_on_one(a, b, _cue(a, 20), _cue(b, 4)), a, b)
    assert cut is not None and cut.a.low_duck is None
    no_kicks = _song(3, start=0.3, kicks=None)
    assert _blend(a, no_kicks).a.low_duck is None
    # a 4-bar blend keeps its one-beat swap, where only one kick falls
    assert _blend(a, b, bars=4).a.low_duck is None


def test_a_duck_reads_and_writes_its_swap_only_when_it_has_one():
    a, b = _song(1), _song(2, start=0.3, kicks=BROKEN_KICKS)
    script = _blend(a, b)
    data = script_json.to_dict(script)
    assert data["a"]["low_duck"]["swap"] == script.a.low_duck.swap
    back = script_json.from_dict(json.loads(json.dumps(data)))
    assert back.a.low_duck == script.a.low_duck
    key = canonical_script(script)["a"]["low_duck"]
    assert key["swap"] == pytest.approx(script.a.low_duck.swap)
    script.a.low_duck = dataclasses.replace(script.a.low_duck, swap=None)
    assert "swap" not in script_json.to_dict(script)["a"]["low_duck"]
    assert "swap" not in canonical_script(script)["a"]["low_duck"]


# --- The engine ----------------------------------------------------------------------------------


def _duck(**changes) -> LowDuck:
    found = LowDuck(start=0.0, end=2.0, hits=(1.0,), ramp=0.5, release=0.1, swap=1.0)
    return dataclasses.replace(found, **changes)


def test_the_dip_is_full_a_lead_early_holds_and_comes_back_over_the_release():
    lead_at = round((1.0 - 0.002) * SAMPLE_RATE)
    gain = duck.duck_gain(_duck(), [1.0], 0, 2 * SAMPLE_RATE)
    full = 10.0 ** (-3.5 / 20.0)

    def at(seconds: float) -> float:
        return float(gain[int(round(seconds * SAMPLE_RATE))])

    assert gain[lead_at] == pytest.approx(full)
    assert at(1.0 + 0.04) == pytest.approx(full)
    assert at(1.0 - 0.002 - duck.ATTACK - 0.001) == 1.0
    assert at(1.0 + 0.045 + 0.1 + 0.001) == 1.0
    assert at(1.0 + 0.045 + 0.05) == pytest.approx(10.0 ** (-3.5 * 0.5 / 20.0), abs=5e-4)
    assert float(gain.min()) == pytest.approx(full)
    # the window eases the depth in: a kick held until 0.295 s, 0.59 of the way up a 0.5 s ramp
    eased = duck.duck_gain(_duck(), [0.25], 0, SAMPLE_RATE)
    assert float(eased.min()) == pytest.approx(10.0 ** (-3.5 * 0.59 / 20.0), abs=1e-4)
    # never deeper than the most a duck may dip
    deep = duck.duck_gain(_duck(depth_db=20.0), [1.0], 0, 2 * SAMPLE_RATE)
    assert float(deep.min()) == pytest.approx(10.0 ** (-LOW_DUCK_MOST_DB / 20.0))
    # two kicks close together take the deeper dip, never the sum
    pair = duck.duck_gain(_duck(), [1.0, 1.02], 0, 2 * SAMPLE_RATE)
    assert float(pair.min()) == pytest.approx(full)


def _kicks(times: list[float], seconds: float = 6.0) -> np.ndarray:
    """A kick at each time: a 55 Hz sine falling away over 0.15 s, stereo float32."""
    out = np.zeros(int(seconds * SAMPLE_RATE), dtype=np.float32)
    shape = np.arange(int(0.15 * SAMPLE_RATE)) / SAMPLE_RATE
    hit = (0.6 * np.sin(2 * np.pi * 55.0 * shape) * np.exp(-shape / 0.05)).astype(np.float32)
    for time in times:
        first = int(round(time * SAMPLE_RATE))
        out[first : first + hit.size] += hit[: out.size - first]
    return np.stack([out, out], axis=1)


BEATS = [0.5 + 0.5 * k for k in range(10)]


def test_each_predicted_kick_snaps_to_the_rise_in_b_within_15_ms():
    placed = _kicks(BEATS)
    late = [time + 0.008 for time in BEATS[2:8]]
    found = duck.snapped(_duck(start=1.0, end=5.0), late, placed)
    assert np.max(np.abs(np.array(found) - np.array(BEATS[2:8]))) < 0.002
    # where nothing rises the prediction stands
    assert duck.snapped(_duck(start=1.0, end=5.0), late, np.zeros_like(placed)) == late


def test_lined_up_kicks_are_ducked_and_flammed_ones_trade_the_low_end_outright():
    window = _duck(start=1.0, end=5.0, hits=tuple(BEATS[2:8]), swap=3.0)
    flat = Curve.constant(1.0)
    same = Warp.identity(0.0, 0.0, 6.0)
    a = _kicks(BEATS)
    low_a, low_b = duck.low_ends(window, a, _kicks(BEATS), flat, flat, same, 0.0)
    assert low_b is None and low_a is not None
    inside = low_a[int(1.0 * SAMPLE_RATE) : int(5.0 * SAMPLE_RATE)]
    assert float(inside.min()) == pytest.approx(10.0 ** (-3.5 / 20.0), abs=1e-3)
    assert np.all(low_a[: int(1.0 * SAMPLE_RATE)] == 1.0)
    assert np.all(low_a[int(5.0 * SAMPLE_RATE) + 1 :] == 1.0)
    # B's kicks 12 ms late: two kicks a quarter cycle apart flam, so the low end changes hands
    swap_a, swap_b = duck.low_ends(
        window, a, _kicks([t + 0.012 for t in BEATS]), flat, flat, same, 0.0
    )
    assert swap_a is not None and swap_b is not None
    before, after = int(2.9 * SAMPLE_RATE), int(3.0 * SAMPLE_RATE)
    assert np.all(swap_a[int(1.0 * SAMPLE_RATE) : before] == 1.0)
    assert np.all(swap_b[int(1.0 * SAMPLE_RATE) : before] == 0.0)
    assert np.all(swap_a[after : int(5.0 * SAMPLE_RATE)] == 0.0)
    assert np.all(swap_b[after : int(5.0 * SAMPLE_RATE)] == 1.0)
    # without a swap to fall back on, the recipe's curves play as drawn
    assert duck.low_ends(
        dataclasses.replace(window, swap=None),
        a,
        _kicks([t + 0.012 for t in BEATS]),
        flat,
        flat,
        same,
        0.0,
    ) == (None, None)


def test_the_engine_plays_a_duck_on_a_and_refuses_one_anywhere_else():
    a, b = _song(1), _song(2, start=0.3, kicks=BROKEN_KICKS)
    script = _blend(a, b)
    assert engine.lacking(script) == frozenset()
    script.b.low_duck = script.a.low_duck
    assert engine.lacking(script) == frozenset({"low_duck"})


def _generator():
    path = ROOT / "tools" / "device_render_golden.py"
    spec = importlib.util.spec_from_file_location("device_render_golden", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_golden_duck_cases_render_as_staged_and_keep_the_low_end_clean():
    for extra in ("librosa", "torch", "soxr", "pyloudnorm", "pedalboard"):
        pytest.importorskip(extra)
    from selecta.audit.checks import audit
    from selecta.render.engine import SongCache, render

    generator = _generator()
    made = generator.songs()
    by_name = dict(zip(("a124", "b124", "b126", "b128", "b132"), made, strict=True))
    resolver = generator.SyntheticResolver({song["id"]: song for song in made})
    found = {case["name"]: case for case in generator.CASES.duck.cases(generator.kit(), by_name)}
    assert set(found) == {"low-duck", "low-duck-swap"}
    for name, case in found.items():
        script = script_json.from_json(script_json.to_json(case["script"]))
        rendered = render(script, cache=SongCache(), resolver=resolver)
        staged = generator.staged(script, resolver)
        assert np.array_equal(staged["limited"], rendered.audio), name
        clash = next(c for c in audit(rendered).checks if c.name == "low end clash")
        assert clash.value <= 0.12, name  # both low ends share at most 12% of the overlap
    # the 30 ms grid is past the narrow nudge (render.pocket_reach off, 20 ms), so there the swap
    # case trades the low end outright; the wide search finds that pocket itself
    swapped = script_json.from_json(script_json.to_json(found["low-duck-swap"]["script"]))
    ducked = script_json.from_json(script_json.to_json(found["low-duck"]["script"]))
    with flags.bound({"render.pocket_reach": False}):
        for script, outright in ((swapped, True), (ducked, False)):
            cache = SongCache()
            count = int(round(script.duration * SAMPLE_RATE))
            source_a = engine._part_source(script.a, resolver, cache)
            source_b = engine._part_source(script.b, resolver, cache)
            placed_a, _ = engine._part_audio(script.a, source_a, count)
            placed_b, _ = engine._part_audio(script.b, source_b, count)
            nudged, nudge = engine._nudge_into_the_pocket(script, placed_a, placed_b)
            low_a, low_b = engine._low_ends(script, placed_a, nudged, nudge)
            assert (low_b is not None) is outright


# --- the duck's variations (`vary.low_duck`) ---------------------------------------------------


def test_a_varied_duck_with_todays_choices_is_todays_and_others_change_depth_and_release(
    monkeypatch,
):
    from selecta.planner_core import variations

    a, b = _song(1), _song(2, start=0.3, kicks=BROKEN_KICKS)
    # the blend stays its standard shape: a forced bass gap would leave no shared low end to duck
    blend = {"render.low_duck": True, "vary.bass_swap_blend": False}
    with flags.bound({**blend, "vary.low_duck": False}):
        today = finish(bass_swap_blend(a, b, _cue(a, 20), _cue(b, 4), bars=8), a, b)
    on = {**blend, "vary.low_duck": True}
    found = {}
    for pick_at in range(3):
        monkeypatch.setattr(
            variations, "pick", lambda choices, k=pick_at: choices[min(k, len(choices) - 1)]
        )
        with flags.bound(on):
            made = finish(bass_swap_blend(a, b, _cue(a, 20), _cue(b, 4), bars=8), a, b)
        found[pick_at] = made
    standard = found[0]
    assert standard.meta[variations.META_KEY]["low_duck"]["name"] == "standard"
    assert standard.a.low_duck == today.a.low_duck
    assert found[1].a.low_duck.depth_db == 2.5
    assert found[1].a.low_duck.release == pytest.approx(today.a.low_duck.release / 2.0)
    assert found[2].a.low_duck.depth_db == 5.0
