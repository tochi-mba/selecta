"""How far the pocket nudge searches (T-20261204-d98f).

The nudge measures how late B's onsets sit from A's over the overlap, 20 ms each way. Two grids
further apart read as no lag, or lock onto a wrong peak nearby; `render.pocket_reach` searches 45
ms, as the audit's beat check and the low duck do. web/src/dsp/render/pocketReach.test.ts checks
the browser's search on the same hits. Synthetic songs only.
"""

from __future__ import annotations

import importlib.util
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from selecta import flags
from selecta.config import SAMPLE_RATE
from selecta.render import dsp, engine
from selecta.render.script import Warp

ROOT = Path(__file__).resolve().parents[1]


def hits(late: float, seconds: float = 8.0) -> np.ndarray:
    """A kick and a click every half second from 0.1 s, `late` seconds late
    (pocketReach.test.ts `hits`)."""
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    out = np.zeros_like(t)
    for start in np.arange(0.1, seconds - 0.5, 0.5) + late:
        since = t - start
        on = since >= 0
        decay = np.exp(-since[on] / 0.04)
        out[on] += decay * (
            0.8 * np.sin(2 * np.pi * 60 * since[on]) + 0.2 * np.sin(2 * np.pi * 2000 * since[on])
        )
    return out


@pytest.mark.parametrize("late", [0.01, 0.03, 0.04])
def test_the_wide_reach_finds_the_gap(late):
    found = dsp.onset_offset(hits(0.0), hits(late), reach=engine.POCKET_REACH_WIDE)
    assert found == pytest.approx(late, abs=0.0015)


def test_the_old_reach_misses_a_gap_past_it():
    found = dsp.onset_offset(hits(0.0), hits(0.03), reach=engine.POCKET_REACH)
    assert found is None or abs(found - 0.03) > 0.005


def test_the_flag_sets_the_reach():
    # on by default since 6 Dec 2026 (T-20261204-d98f)
    assert engine.pocket_reach() == engine.POCKET_REACH_WIDE
    flags.use("-render.pocket_reach")
    assert engine.pocket_reach() == engine.POCKET_REACH


@pytest.fixture(scope="module")
def blend():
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
    cases = {case["name"]: case for case in golden.CASES.core.cases(golden.kit(), by_name)}
    yield cases["blend-8"]["script"], resolver
    flags.use(None)


def _nudge(blend, late: float, on: bool) -> float:
    script, resolver = blend
    flags.use("-vary.*,render.pocket_reach" if on else "-vary.*,-render.pocket_reach")
    moved = replace(
        script, b=replace(script.b, warp=Warp(script.b.warp.output, script.b.warp.source - late))
    )
    return engine.render(moved, resolver=resolver).drift_ms["nudge"]


def test_the_golden_blend_is_nudged_by_its_whole_gap_with_the_flag(blend):
    # measured: off, B 30 ms late was nudged 10.3 ms; on, 29.7
    assert _nudge(blend, 0.03, on=False) == pytest.approx(10.33, abs=0.05)
    assert _nudge(blend, 0.03, on=True) == pytest.approx(30.0, abs=1.0)


def test_a_gap_inside_the_old_reach_is_nudged_as_before(blend):
    assert _nudge(blend, 0.01, on=True) == _nudge(blend, 0.01, on=False)
