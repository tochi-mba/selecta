import { createHash } from 'node:crypto';
import { describe, expect, it } from 'vitest';
import { forgetPitchShifter, loadPitchShifter, PITCH_IMPLEMENTATION } from './pitchShift';
import { SAMPLE_RATE } from './script';
import vendored from './vendor/signalsmith-stretch/SignalsmithStretch.mjs?raw';

// The browser's key move (pitchShift.ts): Signalsmith Stretch, vendored from its official release.

/** Upstream `signalsmith-stretch` 1.3.2 `SignalsmithStretch.mjs`, as published. */
const UPSTREAM_SHA256 = '97530b11d5bc01015af4cde40d6aa55ff10c40aa1294ca4c8c5762027d517a46';

const tone = (seconds: number, hz: number, level = 0.5) =>
  Float32Array.from({ length: Math.round(seconds * SAMPLE_RATE) }, (_, index) => level * Math.sin((2 * Math.PI * hz * index) / SAMPLE_RATE));

/** Frequency from the rising zero crossings between `from` and `to` seconds. */
function frequency(channel: Float32Array, from: number, to: number): number {
  const first = Math.round(from * SAMPLE_RATE);
  const last = Math.round(to * SAMPLE_RATE);
  const crossings: number[] = [];
  for (let index = first + 1; index < last; index += 1) {
    if (channel[index - 1] < 0 && channel[index] >= 0) crossings.push(index - channel[index] / (channel[index] - channel[index - 1]));
  }
  return ((crossings.length - 1) * SAMPLE_RATE) / (crossings[crossings.length - 1] - crossings[0]);
}

/** The largest sample difference: compared as one number, never as arrays (a failing diff of
 * 44,100 floats would take minutes to print). */
function largestDifference(first: Float32Array, second: Float32Array): number {
  expect(first.length).toBe(second.length);
  let most = 0;
  for (let index = 0; index < first.length; index += 1) most = Math.max(most, Math.abs(first[index] - second[index]));
  return most;
}

/** Where each burst starts: the first 1 ms frame at a quarter of the loudest frame's level, after quiet. */
function onsets(channel: Float32Array): number[] {
  const frame = SAMPLE_RATE / 1000;
  const levels: number[] = [];
  for (let start = 0; start + frame <= channel.length; start += frame) {
    let sum = 0;
    for (let index = start; index < start + frame; index += 1) sum += channel[index] * channel[index];
    levels.push(Math.sqrt(sum / frame));
  }
  const loudest = Math.max(...levels);
  const found: number[] = [];
  levels.forEach((level, index) => {
    if (level >= 0.25 * loudest && (index === 0 || levels[index - 1] < 0.25 * loudest) && (found.length === 0 || index - found[found.length - 1] > 100)) found.push(index);
  });
  return found.map((index) => index / 1000);
}

describe('the vendored Signalsmith Stretch', () => {
  it('is the official release byte for byte, but for the two lines marked SelectaDJ', () => {
    const lines = vendored.split('\n');
    const ours = lines.filter((line) => line.includes('SelectaDJ:'));
    expect(ours).toHaveLength(2);
    const upstream = lines.filter((line) => !line.includes('SelectaDJ:')).join('\n');
    expect(createHash('sha256').update(upstream, 'utf8').digest('hex')).toBe(UPSTREAM_SHA256);
  });
});

describe('loadPitchShifter', () => {
  it('moves a tone by the semitones asked, as long as it was', async () => {
    const shifter = await loadPitchShifter();
    expect(shifter?.id).toBe(PITCH_IMPLEMENTATION);
    const input = tone(1, 440);
    for (const semitones of [2, -3]) {
      const [moved, right] = shifter!.shift([input, input], semitones);
      expect(moved.length).toBe(input.length);
      expect(moved.every(Number.isFinite)).toBe(true);
      const wanted = 440 * 2 ** (semitones / 12);
      for (const channel of [moved, right]) expect(Math.abs(frequency(channel, 0.3, 0.7) / wanted - 1)).toBeLessThan(0.005);
      // the channels are processed together, so the same input comes back all but the same
      expect(largestDifference(moved, right)).toBeLessThan(0.01);
    }
  }, 30_000);

  it('keeps every onset where it was, and hands a zero move back untouched', async () => {
    const shifter = (await loadPitchShifter())!;
    // a 60 ms burst every half second, after a quiet start
    const input = new Float32Array(SAMPLE_RATE * 2);
    for (const start of [0.25, 0.75, 1.25]) {
      const burst = tone(0.06, 330, 0.6);
      input.set(burst, Math.round(start * SAMPLE_RATE));
    }
    const [moved] = shifter.shift([input], 4);
    const before = onsets(input);
    const after = onsets(moved);
    expect(after).toHaveLength(before.length);
    after.forEach((time, index) => expect(Math.abs(time - before[index])).toBeLessThanOrEqual(0.006));
    const [same] = shifter.shift([input], 0);
    expect(same).not.toBe(input);
    expect(largestDifference(same, input)).toBe(0);
  }, 30_000);

  it('gives null when the module cannot load, so a key move is refused rather than played unmoved', async () => {
    forgetPitchShifter();
    expect(await loadPitchShifter(() => Promise.reject(new Error('no WebAssembly here')))).toBeNull();
    forgetPitchShifter();
  });
});
