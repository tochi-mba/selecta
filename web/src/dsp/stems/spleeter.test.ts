import { describe, expect, it } from 'vitest';
import { STEM_MODEL, STEM_SEGMENT_SAMPLES } from './model';
import { BINS, FRAME_STEP, frameCount, MODEL_BINS, SEGMENT_FRAMES, segmentCount, separateSpleeter, SPLEETER_SEGMENT_SAMPLES, SPLEETER_STEMS, type MaskRunner } from './spleeter';

const PLANE = SEGMENT_FRAMES * MODEL_BINS;

/** The fixture signal `selecta.separator.spleeter` was run on (values below from numpy). */
function fixture(samples = 9000): [Float32Array, Float32Array] {
  const left = new Float32Array(samples);
  const right = new Float32Array(samples);
  for (let n = 0; n < samples; n += 1) {
    left[n] = 0.5 * Math.sin((2 * Math.PI * 440 * n) / 44100) + 0.25 * Math.sin((2 * Math.PI * 3000 * n) / 44100 + 0.3);
    right[n] = 0.4 * Math.cos((2 * Math.PI * 220 * n) / 44100) + 0.1 * Math.sin((2 * Math.PI * 7000 * n) / 44100);
  }
  return [left, right];
}

/** numpy's |STFT| at [channel, frame, bin] (selecta.separator.spleeter.stft) */
const NUMPY_MAGNITUDES: [number, number, number, number][] = [
  [0, 5, 41, 506.19610595703125], [0, 5, 279, 235.24618530273438], [1, 6, 20, 362.29266357421875],
  [1, 7, 666, 0.0039368970319628716], [0, 12, 100, 1.3668797016143799], [1, 0, 10, 0],
  [0, 4, 1535, 4.569327813896962e-7], [1, 9, 163, 0.035828184336423874],
];
/** numpy's inverse of the spectrum kept up to bin 1535, at [sample, left, right] */
const NUMPY_LOWPASSED: [number, number, number][] = [
  [0, 0.07356561720371246, 0.3572651147842407], [100, -0.20889537036418915, -0.4712744951248169],
  [4500, -0.07983088493347168, -0.28212952613830566], [8999, -0.2119923084974289, 0.32510289549827576],
];

/** Masks giving every bin to one stem (Spleeter's order). */
function allTo(stem: number, seen: Float32Array[] = []): MaskRunner {
  return async (magnitude) => {
    seen.push(magnitude);
    const masks = new Float32Array(SPLEETER_STEMS.length * 2 * PLANE);
    masks.fill(1, stem * 2 * PLANE, (stem + 1) * 2 * PLANE);
    return masks;
  };
}

describe('Spleeter around one ONNX call per segment (spleeter.ts)', () => {
  it('frames as Spleeter does: one frame of zeros in front, 512 frames a segment', () => {
    expect(frameCount(9000)).toBe(13);
    expect(SPLEETER_SEGMENT_SAMPLES).toBe(SEGMENT_FRAMES * FRAME_STEP - 4096);
    expect(segmentCount(SPLEETER_SEGMENT_SAMPLES)).toBe(1);
    expect(segmentCount(SPLEETER_SEGMENT_SAMPLES + 1)).toBe(2);
    expect(STEM_SEGMENT_SAMPLES).toBe(SPLEETER_SEGMENT_SAMPLES);
    expect(BINS).toBe(2049);
  });

  it("sends the network numpy's magnitudes", async () => {
    const [left, right] = fixture();
    const seen: Float32Array[] = [];
    await separateSpleeter(left, right, allTo(0, seen), { order: STEM_MODEL.stems });
    expect(seen).toHaveLength(1);
    for (const [channel, frame, bin, want] of NUMPY_MAGNITUDES) {
      const got = seen[0][channel * PLANE + frame * MODEL_BINS + bin];
      expect(Math.abs(got - want)).toBeLessThanOrEqual(1e-3 + 1e-5 * want);
    }
    // frames past the signal's end are silent
    expect(seen[0][13 * MODEL_BINS + 7]).toBe(0);
  });

  it("inverts as numpy does, and other carries the rest so the stems add up to the mix", async () => {
    const [left, right] = fixture();
    const planes = await separateSpleeter(left, right, allTo(SPLEETER_STEMS.indexOf('vocals')), { order: STEM_MODEL.stems });
    expect(planes).toHaveLength(8);
    const vocals = STEM_MODEL.stems.indexOf('vocals');
    for (const [sample, wantLeft, wantRight] of NUMPY_LOWPASSED) {
      expect(planes[vocals * 2][sample]).toBeCloseTo(wantLeft, 5);
      expect(planes[vocals * 2 + 1][sample]).toBeCloseTo(wantRight, 5);
    }
    for (const [plane, signal] of [[0, left], [1, right]] as const) {
      for (let n = 0; n < signal.length; n += 97) {
        let sum = 0;
        for (let stem = 0; stem < 4; stem += 1) sum += planes[stem * 2 + plane][n];
        expect(sum).toBeCloseTo(signal[n], 5);
      }
    }
    // drums and bass got no mask, so they are silent
    const drums = STEM_MODEL.stems.indexOf('drums');
    expect(Math.max(...planes[drums * 2].map(Math.abs))).toBe(0);
  });

  it('hands everything above the model’s 16.5 kHz to other, so the stems still add up to the mix there (engine audit D20)', async () => {
    // an 18 kHz tone sits above bin 1535 (16.5 kHz): no mask reaches it
    const samples = 20_000;
    const left = new Float32Array(samples);
    const right = new Float32Array(samples);
    for (let n = 0; n < samples; n += 1) {
      left[n] = 0.3 * Math.sin((2 * Math.PI * 18_000 * n) / 44100) + 0.3 * Math.sin((2 * Math.PI * 440 * n) / 44100);
      right[n] = 0.3 * Math.sin((2 * Math.PI * 19_000 * n) / 44100);
    }
    expect(18_000).toBeGreaterThan((MODEL_BINS * 44100) / 4096);
    const planes = await separateSpleeter(left, right, allTo(SPLEETER_STEMS.indexOf('vocals')), { order: STEM_MODEL.stems });
    const vocals = STEM_MODEL.stems.indexOf('vocals');
    const other = STEM_MODEL.stems.indexOf('other');
    let worst = 0;
    for (const [plane, signal] of [[0, left], [1, right]] as const) {
      for (let n = 0; n < samples; n += 1) {
        let sum = 0;
        for (let stem = 0; stem < 4; stem += 1) sum += planes[stem * 2 + plane][n];
        worst = Math.max(worst, Math.abs(sum - signal[n]));
      }
    }
    expect(worst).toBeLessThan(1e-5);
    // away from the edges, the right channel (19 kHz only) is all in other and none in vocals
    const middle = (plane: Float32Array) => Math.max(...plane.subarray(5_000, 15_000).map(Math.abs));
    expect(middle(planes[vocals * 2 + 1])).toBeLessThan(1e-3);
    expect(middle(planes[other * 2 + 1])).toBeGreaterThan(0.29);
  });

  it('runs a long window a segment at a time, reports progress and stops when cancelled', async () => {
    const samples = SEGMENT_FRAMES * FRAME_STEP * 2 + 10; // 1029 frames: three segments
    const left = new Float32Array(samples).fill(0.1);
    const right = new Float32Array(samples).fill(-0.1);
    const progress: number[] = [];
    const planes = await separateSpleeter(left, right, allTo(3), { order: STEM_MODEL.stems, onProgress: (done) => progress.push(done) });
    expect(progress).toEqual([0, 1, 2, 3]);
    expect(planes.every((plane) => plane.length === samples)).toBe(true);
    let calls = 0;
    await expect(separateSpleeter(left, right, async (magnitude) => { calls += 1; return allTo(0)(magnitude); }, {
      order: STEM_MODEL.stems,
      isCancelled: () => calls >= 1,
    })).rejects.toThrow(/cancelled/);
    expect(calls).toBe(1);
  });

  it('refuses masks of the wrong size and an order that does not name each stem', async () => {
    const [left, right] = fixture(100);
    await expect(separateSpleeter(left, right, async () => new Float32Array(3), { order: STEM_MODEL.stems })).rejects.toThrow(/wrong size/);
    await expect(separateSpleeter(left, right, allTo(0), { order: ['vocals', 'vocals', 'bass', 'other'] })).rejects.toThrow(/order/);
  });
});
