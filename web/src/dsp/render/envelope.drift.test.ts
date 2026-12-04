import { describe, expect, it } from 'vitest';
import { DRIFT_MOST_RATE, rateLimited } from './envelope';

// tests/test_drift_correction.py: the same cases, so both engines cap the drift correction alike
const centres = Array.from({ length: 10 }, (_, index) => index * 0.5);

describe('rateLimited', () => {
  it('follows a jumping lag no faster than the cap', () => {
    const out = rateLimited(centres, [0, 0, 0.07, -0.05, 0.08, 0, 0, 0, 0.001, 0.002], DRIFT_MOST_RATE);
    for (let index = 1; index < out.length; index += 1) {
      expect(Math.abs(out[index] - out[index - 1]) / 0.5).toBeLessThanOrEqual(DRIFT_MOST_RATE + 1e-12);
    }
    expect(out[0]).toBe(0);
    expect(DRIFT_MOST_RATE).toBe(0.006);
  });

  it('follows the slow drift the correction is for exactly', () => {
    const lags = centres.map((centre) => centre * 0.0013);
    rateLimited(centres, lags, DRIFT_MOST_RATE).forEach((lag, index) => expect(lag).toBeCloseTo(lags[index], 12));
  });
});
