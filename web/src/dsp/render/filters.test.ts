/** The sweep filter run member by member over the stretch each is used (T-20261126-1ed4), against
 * every member over the whole clip as before. The golden tests check both against the Python. */
import { describe, expect, it } from 'vitest';
import { type Channels, lowpassSection, settleSamples, sweepFilter, sweepFilterWhole } from './filters';
import { SAMPLE_RATE } from './script';

/** A repeatable stereo signal with every band in it: a sum of tones and a seeded noise. */
function signal(seconds: number): Channels {
  const count = Math.trunc(seconds * SAMPLE_RATE);
  let seed = 7;
  const noise = () => {
    seed = (seed * 1_103_515_245 + 12_345) % 2_147_483_648;
    return seed / 2_147_483_648 - 0.5;
  };
  return [0, 1].map((c) => {
    const out = new Float32Array(count);
    for (let index = 0; index < count; index += 1) {
      const t = index / SAMPLE_RATE;
      out[index] = 0.3 * Math.sin(2 * Math.PI * 55 * t + c) + 0.2 * Math.sin(2 * Math.PI * 880 * t) + 0.3 * noise();
    }
    return out;
  });
}

/** Cutoffs held at `from`, swept geometrically to `to` between the seconds given, then held. */
function sweep(count: number, from: number, to: number, start: number, stop: number): Float32Array {
  const out = new Float32Array(count);
  for (let index = 0; index < count; index += 1) {
    const at = Math.min(Math.max((index / SAMPLE_RATE - start) / (stop - start), 0), 1);
    out[index] = from * (to / from) ** at;
  }
  return out;
}

function largestGap(a: Channels, b: Channels): number {
  let gap = 0;
  a.forEach((channel, c) => {
    for (let index = 0; index < channel.length; index += 1) gap = Math.max(gap, Math.abs(channel[index] - b[c][index]));
  });
  return gap;
}

describe('the sweep filter over the stretch each member is used', () => {
  it('forgets where it began within a second, even at 10 Hz', () => {
    expect(settleSamples(lowpassSection(10))).toBeLessThan(SAMPLE_RATE);
    expect(settleSamples(lowpassSection(10))).toBeGreaterThan(settleSamples(lowpassSection(10_000)));
  });

  it('matches every member over the whole clip, a lowpass down and a highpass up', () => {
    const audio = signal(16);
    const count = audio[0].length;
    for (const [cutoffs, highpass] of [
      [sweep(count, 19_000, 25, 3, 12), false],
      [sweep(count, 20, 8_000, 2, 14), true],
      // a sweep that turns back, and a short one near the clip's start
      [Float32Array.from(sweep(count, 400, 6_000, 1, 6), (value, index) => (index > 10 * SAMPLE_RATE ? 900 : value)), false],
      [sweep(count, 15_000, 100, 0.1, 0.6), false],
    ] as const) {
      const fast = sweepFilter(audio, cutoffs, highpass);
      const whole = sweepFilterWhole(audio, cutoffs, highpass);
      // measured: at most 1.9e-9, a float32 step; the golden tolerance is 1e-6
      expect(largestGap(fast, whole)).toBeLessThan(1e-7);
    }
  }, 120_000);

  it('is quicker than filtering every member over the whole clip', () => {
    const audio = signal(30);
    const cutoffs = sweep(audio[0].length, 19_000, 25, 6, 22);
    let began = performance.now();
    sweepFilterWhole(audio, cutoffs, false);
    const whole = performance.now() - began;
    began = performance.now();
    sweepFilter(audio, cutoffs, false);
    const fast = performance.now() - began;
    console.info(`sweep of 30 s: ${whole.toFixed(0)} ms whole, ${fast.toFixed(0)} ms by stretch`);
    expect(fast).toBeLessThan(whole);
  }, 120_000);
});
