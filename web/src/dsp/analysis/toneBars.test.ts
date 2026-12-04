import { describe, expect, it } from 'vitest';
import { TONE_DB_RANGE, toneBars } from './features';

// The tone bars (render.tone_match): each bar's bass and treble against its middle, in dB, as
// Python's `features.tone_bars` measures them (the device-analysis goldens hold whole songs to it).

describe('tone bars', () => {
  it('reads each bar\'s mean band power against its middle, a silent bar as 0 dB, within the range', () => {
    // six frames, three bars of two frames each
    const low = Float64Array.from([8, 12, 0, 0, 1e6, 1e6]);
    const mid = Float64Array.from([1, 1, 0, 0, 1, 1]);
    const high = Float64Array.from([0.05, 0.15, 0, 0, 0, 0]);
    const tone = toneBars(low, mid, high, Int32Array.from([0, 2, 4, 6]), 6);
    expect(tone.low).toBeInstanceOf(Float32Array);
    expect(Array.from(tone.low)).toEqual([Math.fround(10), 0, TONE_DB_RANGE[1]]);
    expect(Array.from(tone.high)).toEqual([Math.fround(-10), 0, TONE_DB_RANGE[0]]);
  });

  it('gives a bar shorter than a frame the frame it starts in, as Python does', () => {
    const low = Float64Array.from([100, 1]);
    const mid = Float64Array.from([1, 1]);
    const tone = toneBars(low, mid, mid, Int32Array.from([0, 0, 2]), 2);
    expect(tone.low[0]).toBeCloseTo(20, 5);
    expect(tone.low[1]).toBeCloseTo(10 * Math.log10(50.5), 5);
    expect(Array.from(tone.high)).toEqual([0, 0]);
  });
});
