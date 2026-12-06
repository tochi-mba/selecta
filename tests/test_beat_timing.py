"""The audit times beats on each side before its sweep filters (T-20261204-8246).

A filter moves no beat, but it takes a side's attacks away, so the strongest onset near a beat is
often another one: a filter sweep between two songs on one exact grid read 15.2 ms apart on its
filtered sides, and the stretched sweep-128 37.7 ms. `render` keeps each filtered side without
its filters (`Rendered.a_beats`) and the audit times beats there. The browser does the same
(web/src/dsp/render/engine.ts `applyMoves`), held to Python by the device-render goldens.
Synthetic songs of the device-render golden kit only.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from selecta import flags
from selecta.audit import checks
from selecta.render import engine, script_json
from selecta.render.engine import SongCache, render

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def kit():
    for extra in ("librosa", "torch", "soxr", "pyloudnorm", "pedalboard"):
        pytest.importorskip(extra)
    path = ROOT / "tools" / "device_render_golden.py"
    spec = importlib.util.spec_from_file_location("device_render_golden", path)
    golden = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(golden)
    flags.use("-vary.*")
    made = golden.songs()
    by_name = dict(zip(("a124", "b124", "b126", "b128", "b132"), made, strict=True))
    resolver = golden.SyntheticResolver({song["id"]: song for song in made})
    yield golden, by_name, resolver
    flags.use(None)


def _case(kit, name: str):
    golden, by_name, resolver = kit
    cases = {case["name"]: case for case in golden.CASES.core.cases(golden.kit(), by_name)}
    script = script_json.from_json(script_json.to_json(cases[name]["script"]))
    return script, resolver


def test_a_filtered_side_keeps_its_unfiltered_twin_and_an_unfiltered_one_does_not(kit):
    script, resolver = _case(kit, "filter-sweep-8")
    assert script.a.highpass is not None and script.b.lowpass is not None
    rendered = render(script, cache=SongCache(), resolver=resolver)
    assert rendered.a_beats is not None and rendered.b_beats is not None
    # the twin is the dry side with the filters left out and every other move kept
    count = rendered.audio.shape[0]
    source = engine._part_source(script.a, resolver, SongCache())
    placed, _ = engine._part_audio(script.a, source, count)
    plain = script_json.from_json(script_json.to_json(script))
    plain.a.highpass = None
    dry, _ = engine._apply_moves(plain.a, placed)
    assert np.array_equal(rendered.a_beats, dry)
    assert not np.array_equal(rendered.a_dry, dry)
    blend, _ = _case(kit, "blend-8")
    unfiltered = render(blend, cache=SongCache(), resolver=resolver)
    assert unfiltered.a_beats is None and unfiltered.b_beats is None


def test_a_filter_sweep_on_one_grid_reads_its_beats_together(kit):
    script, resolver = _case(kit, "filter-sweep-8")
    rendered = render(script, cache=SongCache(), resolver=resolver)
    assert checks._beat_alignment(rendered).value == 0.0
    # on the filtered sides, as the audit used to time them, the same beats read 15 ms apart
    filtered = engine.Rendered(script, rendered.audio, rendered.a_dry, rendered.b_dry)
    assert checks._beat_alignment(filtered).value == pytest.approx(15.2, abs=0.5)


def test_sweep_128_is_inside_the_beat_limit_with_rubber_band(kit):
    script, resolver = _case(kit, "sweep-128")
    found = checks._beat_alignment(render(script, cache=SongCache(), resolver=resolver))
    assert found.passed and found.value == pytest.approx(14.5, abs=1.5)
