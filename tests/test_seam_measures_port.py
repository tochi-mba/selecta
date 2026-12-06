"""The audit's unjudged seam measures, `kick_lag_ms` and `switch_step_lu`, on numbers the browser's
port (web/src/dsp/render/auditMeasures.test.ts) pins too (T-20261201-4fff).

The golden blend-8 script's overlap, with each side a kick and click every half second and B's a
few milliseconds late; the clip is A then B at another level, so the switch steps. Synthetic
audio only.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from selecta.audit.checks import kick_lag_ms, switch_step_lu
from selecta.config import SAMPLE_RATE
from selecta.render import script_json
from selecta.render.engine import Rendered

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "web" / "src" / "dsp" / "golden" / "device-render" / "blend-8.json"


def hits(late: float, count: int) -> np.ndarray:
    """A kick and a click every half second from 0.1 s, `late` seconds late, stereo float32
    (auditMeasures.test.ts `hits`)."""
    t = np.arange(count) / SAMPLE_RATE
    out = np.zeros(count)
    for start in np.arange(0.1, count / SAMPLE_RATE - 0.5, 0.5) + late:
        since = t - start
        on = since >= 0
        tone = 0.8 * np.sin(2 * np.pi * 60 * since[on]) + 0.2 * np.sin(2 * np.pi * 2000 * since[on])
        out[on] += np.exp(-since[on] / 0.04) * tone
    return np.repeat(out.astype(np.float32)[:, None], 2, axis=1)


@pytest.fixture(scope="module")
def script():
    data = json.loads(FIXTURE.read_text("utf-8"))["script"]
    return script_json.from_json(json.dumps(data))


def _rendered(script, late: float) -> Rendered:
    count = int(round(script.duration * SAMPLE_RATE))
    a, b = hits(0.0, count), hits(late, count)
    switch = int(script.overlap[1] * SAMPLE_RATE)
    clip = np.concatenate([a[:switch] * 0.5, b[switch:]]).astype(np.float32)
    return Rendered(script, clip, a, b)


@pytest.mark.parametrize(("late", "lag"), [(0.0, 0.0), (0.012, 12.0), (-0.03, -30.0)])
def test_the_kick_lag_is_how_late_bs_kicks_land(script, late, lag):
    assert kick_lag_ms(_rendered(script, late)) == pytest.approx(lag, abs=0.6)


def test_the_switch_step_is_the_level_change_at_the_overlaps_end(script):
    # A plays at half level up to the switch: 6.02 dB quieter
    assert switch_step_lu(_rendered(script, 0.0)) == pytest.approx(6.02, abs=0.02)


def test_the_numbers_the_browser_pins(script):
    # auditMeasures.test.ts expects the same, from the port
    assert kick_lag_ms(_rendered(script, 0.0127)) == 12.8
    assert switch_step_lu(_rendered(script, 0.0127)) == 6.02
