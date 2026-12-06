"""The entry level check on cut-style moves (T-20261204-ce7f): a plain cut is read either side of
the cut, and a cut that thins A on purpose before B slams in (filter drop, drop swap, loop roll)
is read against A before the thinning, as a drop lift's kill is (`audit.entry_before_shaping`).
The browser's audit (web/src/dsp/render/audit.ts) reads the same place: entryLevel.test.ts holds
it to the same numbers. Synthetic arrays and the device-render golden kit's songs only."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from selecta import flags
from selecta.audit import checks
from selecta.config import SAMPLE_RATE
from selecta.planner_core import shaped_exit
from selecta.planner_core.finish import finish
from selecta.render import script_json
from selecta.render.engine import Rendered

ROOT = Path(__file__).resolve().parents[1]


def _part(song, start, duration, gain, out0=0.0):
    return {
        "source": {"song": song, "role": "mix"},
        "window_origin": 0,
        "facts": {"gain_db": 0},
        "warp": {"output": [out0, out0 + duration], "source": [start, start + duration]},
        "gain": gain,
        "low": [[0, 1]],
        "mid": [[0, 1]],
        "high": [[0, 1]],
        "highpass": None,
        "lowpass": None,
        "echo": None,
        "echo_send": None,
        "wash": None,
        "wash_send": None,
        "render_from": None,
        "render_until": None,
        "follows_b": False,
    }


def _cut(style: str = "cut_on_one", **meta):
    """A cut at 6 s: A until it, B from it."""
    return script_json.from_json(
        json.dumps(
            {
                "schema": 1,
                "facts_version": 1,
                "style": style,
                "duration": 10,
                "overlap": [6, 6],
                "expects_beats_aligned": False,
                "quiet_allowed": 0,
                "extras": [],
                "meta": {"cut": 6, **meta},
                "a": _part(1, 30, 6.02, [[5.99, 1], [6.01, 0]]),
                "b": _part(2, 0, 4.0, [[5.98, 0], [6.0, 1]], out0=5.98),
            }
        )
    )


def _levels(shaped_from: float, plain=0.5, thinned=0.1) -> np.ndarray:
    """A at `plain` until `shaped_from`, thinned to `thinned` until the cut at 6 s, then B at
    `plain`: B matches A as it played."""
    times = np.arange(10 * SAMPLE_RATE) / SAMPLE_RATE
    level = np.where((times >= shaped_from) & (times < 6.0), thinned, plain).astype(np.float32)
    return np.stack([level, level], axis=1)


def test_a_plain_cut_is_read_either_side_of_the_cut():
    audio = _levels(6.0)
    assert checks._entry_level(Rendered(_cut(), audio, audio, audio)).value == pytest.approx(0.0)
    hot = audio.copy()
    hot[6 * SAMPLE_RATE :] *= 10 ** (3.0 / 20)
    found = checks._entry_level(Rendered(_cut(), hot, hot, hot))
    assert not found.passed and found.value == pytest.approx(3.0, abs=1e-3)


def test_a_shaped_exit_is_read_before_the_shaping_began():
    audio = _levels(4.5)
    thinned = checks._entry_level(Rendered(_cut(), audio, audio, audio))
    # its last 3 s: half at 0.5, half thinned to 0.1
    expected = 20 * np.log10(0.5 / np.sqrt((0.5**2 + 0.1**2) / 2))
    assert not thinned.passed and thinned.value == pytest.approx(expected, abs=0.01)
    marked = Rendered(_cut("hp_tension_cut", entry_from=4.5), audio, audio, audio)
    assert checks._entry_level(marked).value == pytest.approx(0.0, abs=1e-6)


def test_a_short_plain_lead_is_read_down_to_its_least_and_no_further():
    least = checks.ENTRY_SHAPED_LEAST_SECONDS
    audio = _levels(least + 0.01)
    found = checks._entry_level(Rendered(_cut(entry_from=least + 0.01), audio, audio, audio))
    assert found.detail == "" and found.value == pytest.approx(0.0, abs=1e-6)
    short = _levels(least - 0.01)
    found = checks._entry_level(Rendered(_cut(entry_from=least - 0.01), short, short, short))
    assert found.passed and found.detail == "too short"
    # without a shaped exit a lead under a second is too short, as it always was
    found = checks._entry_level(Rendered(_cut(), audio[: 7 * SAMPLE_RATE], audio, audio))
    assert found.detail == ""


def test_a_mark_after_the_overlap_or_not_a_number_changes_nothing():
    audio = _levels(4.5)
    plain = checks._entry_level(Rendered(_cut(), audio, audio, audio)).value
    for meta in ({"entry_from": 7.0}, {"entry_from": True}, {"entry_from": "4.5"}):
        assert checks._entry_level(Rendered(_cut(**meta), audio, audio, audio)).value == plain


# --- where the planner marks it -------------------------------------------------------------------


def _golden():
    for extra in ("librosa", "torch", "soxr", "pyloudnorm", "pedalboard"):
        pytest.importorskip(extra)
    path = ROOT / "tools" / "device_render_golden.py"
    spec = importlib.util.spec_from_file_location("device_render_golden", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _kit():
    golden = _golden()
    made = golden.songs()
    by_name = dict(zip(("a124", "b124", "b126", "b128", "b132"), made, strict=True))
    a, b = golden.song_info(by_name["a124"]), golden.song_info(by_name["b124"])
    resolver = golden.SyntheticResolver({song["id"]: song for song in made})
    return golden, a, b, resolver


@pytest.fixture
def standard_shapes():
    """Every move in its standard shape, as the golden fixtures make them."""
    flags.use("-vary.*")
    yield
    flags.use(None)


def test_the_finishing_pass_marks_the_three_shaped_cuts_and_nothing_else(standard_shapes):
    from selecta.planner_core.recipes import exits

    golden, a, b, _ = _kit()
    keys = {"hp_tension_cut": "sweep_start", "drop_swap": "breath_start"}
    keys["loop_roll_build"] = "roll_start"
    assert shaped_exit.SHAPING_STARTS == keys
    for name in (*keys, "cut_on_one", "echo_out", "vinyl_brake"):
        made = getattr(exits, name)(a, b, golden.cue(a, 20), golden.cue(b, 4))
        with flags.bound({"audit.entry_before_shaping": True}):
            marked = finish(made, a, b)
        with flags.bound({"audit.entry_before_shaping": False}):
            unmarked = finish(made, a, b)
        assert "entry_from" not in unmarked.meta, name
        if name in keys:
            assert marked.meta["entry_from"] == made.meta[keys[name]] < made.overlap[0]
            # the mark travels in the script, so the device's audit reads the same place
            back = script_json.from_json(script_json.to_json(marked))
            assert back.meta["entry_from"] == marked.meta["entry_from"]
        else:
            assert "entry_from" not in marked.meta, name


def test_on_two_songs_at_one_loudness_the_filter_drop_and_loop_roll_now_pass(standard_shapes):
    from selecta.audit.checks import audit
    from selecta.planner_core.recipes import exits
    from selecta.render.engine import SongCache, render

    golden, a, b, resolver = _kit()

    def entry(script) -> float:
        rendered = render(script, cache=SongCache(), resolver=resolver)
        return next(c.value for c in audit(rendered).checks if c.name == "entry level")

    for name, before, after in (("hp_tension_cut", 9.22, 0.66), ("loop_roll_build", 4.0, 0.23)):
        made = getattr(exits, name)(a, b, golden.cue(a, 20), golden.cue(b, 4))
        assert entry(made) == pytest.approx(before, abs=0.05), name
        marked = shaped_exit.apply(made, a, b)
        assert entry(marked) == pytest.approx(after, abs=0.05), name
        assert entry(marked) <= checks.ENTRY_LEVEL_LIMIT_DB
    plain = exits.cut_on_one(a, b, golden.cue(a, 20), golden.cue(b, 4))
    assert shaped_exit.apply(plain, a, b) is plain
    assert entry(plain) == pytest.approx(0.86, abs=0.05)
