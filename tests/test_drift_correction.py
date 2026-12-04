"""The stretch's drift correction (`render.dsp.correct_drift`) never bends the pitch.

Reel dj-craft-1, clip 12: on a soft intro with few onsets the measured lag jumped 72 ms within
seconds, and following it resampled the overlap by up to 18%, a bend of almost three semitones the
owner heard as "the pitch shift". The lag may now change by at most `DRIFT_MOST_RATE` seconds per
second (a 0.6% resample, about 10 cents; real drift asked for up to 0.47%); the browser does the
same (envelope.ts `rateLimited`)."""

from __future__ import annotations

import numpy as np

from selecta.render import dsp

CENTRES = np.arange(10) * 0.5


def test_a_jumping_lag_is_followed_no_faster_than_the_cap():
    lags = np.array([0.0, 0.0, 0.07, -0.05, 0.08, 0.0, 0.0, 0.0, 0.001, 0.002])
    out = dsp._rate_limited(CENTRES, lags, dsp.DRIFT_MOST_RATE)
    assert np.all(np.abs(np.diff(out) / np.diff(CENTRES)) <= dsp.DRIFT_MOST_RATE + 1e-12)
    assert out[0] == 0.0
    assert dsp.DRIFT_MOST_RATE == 0.006  # 1200 * log2(1.006): about 10 cents at most


def test_the_slow_drift_the_correction_is_for_is_followed_exactly():
    lags = CENTRES * 0.0013  # Rubber Band's usual wander, 1.3 ms a second
    assert np.allclose(dsp._rate_limited(CENTRES, lags, dsp.DRIFT_MOST_RATE), lags)
