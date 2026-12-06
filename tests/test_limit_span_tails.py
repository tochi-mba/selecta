"""The limiter's span reaches past every echo and wash tail, measured on the rendered tails
(T-20261204-2b28).

`limit_span` reads how long a send rings from the script alone, so both engines find the same
samples: an echo's repeats above 1% times its delay, a wash's room response, 1.5 times its decay
plus 15 ms. These render the device-render golden kit's echo out, delay throw and reverb wash and
find the last sample of each tail within 100 dB of its peak. An echo's span ends 47 to 49 ms
after it: `dsp.echo_tail` stops at the same 1%, its repeats exactly a delay apart, so the count
is the tail itself, and the 50 ms `PAD` covers the zero-phase filters' few milliseconds of
ringing. A wash's span is its room response's whole length, ending about 0.1 s after the tail
falls 100 dB under its peak. web/src/dsp/render/limitSpan.test.ts measures the same in the
browser. Synthetic songs only.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from selecta import flags
from selecta.config import SAMPLE_RATE
from selecta.render import limit_span, script_json

ROOT = Path(__file__).resolve().parents[1]
FLOOR_DB = -100.0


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
    cases = {case["name"]: case for case in golden.CASES.core.cases(golden.kit(), by_name)}
    yield golden, cases, resolver
    flags.use(None)


def _tail_and_span(kit, name: str) -> tuple[float, float]:
    """Where the case's echo or wash tail last sounds within `FLOOR_DB` of its peak, and where
    the limiter's span ends, in seconds."""
    golden, cases, resolver = kit
    script = script_json.from_json(script_json.to_json(cases[name]["script"]))
    stages = golden.staged(script, resolver)
    tails = np.max(np.abs(stages["tails_a"] + stages["tails_b"]), axis=1)
    loud = np.nonzero(tails > tails.max() * 10 ** (FLOOR_DB / 20))[0]
    _, end = limit_span.samples(script, tails.shape[0])
    return float(loud[-1]) / SAMPLE_RATE, end / SAMPLE_RATE


@pytest.mark.parametrize("name", ["echo-out", "delay-throw"])
def test_an_echos_span_is_its_tail_and_the_pad(kit, name):
    tail, end = _tail_and_span(kit, name)
    assert tail < end
    # neither short of the tail nor long past it: the pad, less the filters' ringing
    assert end - tail == pytest.approx(limit_span.PAD, abs=0.005)


def test_a_washs_span_reaches_past_its_tail(kit):
    tail, end = _tail_and_span(kit, "reverb-wash")
    assert tail < end <= tail + 0.15
