import { describe, expect, it } from 'vitest';
import { ATTACK, duckGain, LOW_DUCK_MOST_DB, lowEnds, snapped } from './duck';
import type { Channels } from './filters';
import { limit, limitMeasured, peaksDb, truePeakDb, truePeaks } from './peakLimit';
import { Curve, type LowDuck, SAMPLE_RATE, Warp } from './script';

// The kick-keyed low duck as the browser renders it (duck.ts), with the numbers
// tests/test_low_duck.py holds the Python engine to; sample-for-sample parity is the device-render
// golden cases low-duck and low-duck-swap (tools/golden_cases/duck.py).

const duck = (changes: Partial<LowDuck> = {}): LowDuck => ({ start: 0, end: 2, hits: [1], ramp: 0.5, release: 0.1, depthDb: 3.5, hold: 0.045, lead: 0.002, swap: 1, ...changes });
const db = (value: number): number => 10 ** (value / 20);
const minimum = (values: ArrayLike<number>, from = 0, to = values.length): number => {
  let least = Infinity;
  for (let index = from; index < to; index += 1) least = Math.min(least, values[index]);
  return least;
};

/** A kick at each time: a 55 Hz sine falling away over 0.15 s, stereo float32. */
function kicks(times: number[], seconds = 6): Channels {
  const out = new Float32Array(Math.trunc(seconds * SAMPLE_RATE));
  const length = Math.trunc(0.15 * SAMPLE_RATE);
  for (const time of times) {
    const first = Math.round(time * SAMPLE_RATE);
    for (let k = 0; k < length && first + k < out.length; k += 1) {
      const t = k / SAMPLE_RATE;
      out[first + k] += Math.fround(0.6 * Math.sin(2 * Math.PI * 55 * t) * Math.exp(-t / 0.05));
    }
  }
  return [out, Float32Array.from(out)];
}

const BEATS = Array.from({ length: 10 }, (_, k) => 0.5 + 0.5 * k);

describe('the kick-keyed low duck', () => {
  it('dips to full depth a lead early, holds, and comes back over the release', () => {
    const gain = duckGain(duck(), [1], 0, 2 * SAMPLE_RATE);
    const at = (seconds: number) => gain[Math.round(seconds * SAMPLE_RATE)];
    expect(gain[Math.round((1 - 0.002) * SAMPLE_RATE)]).toBeCloseTo(db(-3.5), 12);
    expect(at(1 + 0.04)).toBeCloseTo(db(-3.5), 12);
    expect(at(1 - 0.002 - ATTACK - 0.001)).toBe(1);
    expect(at(1 + 0.045 + 0.1 + 0.001)).toBe(1);
    expect(Math.abs(at(1 + 0.045 + 0.05) - db(-3.5 * 0.5))).toBeLessThan(5e-4);
    expect(minimum(gain)).toBeCloseTo(db(-3.5), 12);
    // a kick held until 0.295 s is 0.59 of the way up a 0.5 s ramp
    expect(Math.abs(minimum(duckGain(duck(), [0.25], 0, SAMPLE_RATE)) - db(-3.5 * 0.59))).toBeLessThan(1e-4);
    expect(minimum(duckGain(duck({ depthDb: 20 }), [1], 0, 2 * SAMPLE_RATE))).toBeCloseTo(db(-LOW_DUCK_MOST_DB), 12);
    // two kicks close together take the deeper dip, never the sum
    expect(minimum(duckGain(duck(), [1, 1.02], 0, 2 * SAMPLE_RATE))).toBeCloseTo(db(-3.5), 12);
  });

  it('snaps each predicted kick to the rise in B within 15 ms, and keeps it where nothing rises', () => {
    const placed = kicks(BEATS);
    const late = BEATS.slice(2, 8).map((time) => time + 0.008);
    const found = snapped(duck({ start: 1, end: 5 }), late, placed);
    found.forEach((time, index) => expect(Math.abs(time - BEATS[2 + index])).toBeLessThan(0.002));
    expect(snapped(duck({ start: 1, end: 5 }), late, kicks([]))).toEqual(late);
  });

  it('ducks lined-up kicks, and trades the low end outright on the swap when they flam', () => {
    const window = duck({ start: 1, end: 5, hits: BEATS.slice(2, 8), swap: 3 });
    const flat = Curve.constant(1);
    const same = Warp.identity(0, 0, 6);
    const a = kicks(BEATS);
    const ducked = lowEnds(window, a, kicks(BEATS), flat, flat, same, 0);
    expect(ducked.b).toBeNull();
    const lowA = ducked.a as Float32Array;
    expect(Math.abs(minimum(lowA, SAMPLE_RATE, 5 * SAMPLE_RATE) - db(-3.5))).toBeLessThan(1e-3);
    expect(minimum(lowA, 0, SAMPLE_RATE)).toBe(1);
    expect(minimum(lowA, 5 * SAMPLE_RATE + 1)).toBe(1);
    // B's kicks 12 ms late: a quarter cycle of a 55 Hz kick apart
    const late = kicks(BEATS.map((time) => time + 0.012));
    const swapped = lowEnds(window, a, late, flat, flat, same, 0);
    const swapA = swapped.a as Float32Array;
    const swapB = swapped.b as Float32Array;
    const before = Math.trunc(2.9 * SAMPLE_RATE);
    const after = 3 * SAMPLE_RATE;
    expect(swapA.subarray(SAMPLE_RATE, before).every((value) => value === 1)).toBe(true);
    expect(swapB.subarray(SAMPLE_RATE, before).every((value) => value === 0)).toBe(true);
    expect(swapA.subarray(after, 5 * SAMPLE_RATE).every((value) => value === 0)).toBe(true);
    expect(swapB.subarray(after, 5 * SAMPLE_RATE).every((value) => value === 1)).toBe(true);
    // without a swap to fall back on, the recipe's curves play as drawn
    expect(lowEnds({ ...window, swap: null }, a, late, flat, flat, same, 0)).toEqual({ a: null, b: null });
  });
});

describe('one true-peak envelope for the limiter and the audit (engine audit D10)', () => {
  const loud = (): Channels => {
    const channel = new Float32Array(SAMPLE_RATE);
    for (let k = 0; k < channel.length; k += 1) channel[k] = Math.fround(0.5 * Math.sin((2 * Math.PI * 997 * k) / SAMPLE_RATE) + (k > 20_000 && k < 22_000 ? 0.7 : 0));
    return [channel, Float32Array.from(channel, (value) => Math.fround(value * 0.9))];
  };

  it('hands back exactly the true peaks of the clip it returns, measuring again only where it changed', () => {
    const audio = loud();
    const measured = limitMeasured(audio);
    expect(measured.audio).not.toBe(audio);
    expect(measured.audio).toEqual(limit(audio));
    expect(measured.peaks).toEqual(truePeaks(measured.audio));
    expect(peaksDb(measured.peaks)).toBe(truePeakDb(measured.audio));
  });

  it('returns the input and its own envelope when nothing is over the ceiling', () => {
    const quiet = loud().map((channel) => Float32Array.from(channel, (value) => Math.fround(value * 0.3)));
    const measured = limitMeasured(quiet);
    expect(measured.audio).toBe(quiet);
    expect(measured.peaks).toEqual(truePeaks(quiet));
  });
});
