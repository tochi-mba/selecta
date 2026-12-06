/** Spleeter's 4-stem separation around one ONNX call per segment (ADR-0459 Tier 3).
 *
 * Spleeter (Deezer, MIT) is an STFT-mask model, so unlike htdemucs it never sees audio: this file
 * does what the Python separator (src/selecta/separator/spleeter.py) does, around the network that
 * `tools/spleeter_onnx_export.py` exports.
 *
 * 1. STFT: a 4096-sample periodic Hann window every 1024 samples, with one frame of zeros in front.
 * 2. Frames go to the network 512 at a time (11.8 s of audio): the magnitude of bins 0 to 1535
 *    (16.5 kHz) in, a ratio mask per stem out. The last segment is padded with silent frames.
 * 3. Each stem is the mix's spectrum times its mask (no mask above 1535 bins), inverted with the
 *    same window and scaled by 2/3, with the frame of zeros removed again.
 * 4. `other` also gets whatever the masks leave of the mix (everything above 16.5 kHz and the
 *    window's edges), so the four stems add up to the input and a move that hands back to the
 *    whole song changes nothing in the sound.
 *
 * Work is done one segment at a time, so memory stays at one segment's spectrum and masks
 * whatever the window's length. Double precision throughout, as fftPlan.ts is.
 */

import { RealFft } from '../analysis/fftPlan';
import { ComplexFft } from '../render/convolve';
import { SeparationCancelled } from './chunked';

export const SPLEETER_STEMS = ['vocals', 'drums', 'bass', 'other'] as const;
export const FRAME_LENGTH = 4096;
export const FRAME_STEP = 1024;
export const BINS = FRAME_LENGTH / 2 + 1;
export const SEGMENT_FRAMES = 512;
export const MODEL_BINS = 1536;
const WINDOW_COMPENSATION = 2 / 3;

/** Samples whose STFT is exactly one segment: one network call, the benchmark's window. */
export const SPLEETER_SEGMENT_SAMPLES = SEGMENT_FRAMES * FRAME_STEP - FRAME_LENGTH;

/** One segment's magnitudes in, its masks out: [1, 2, 512, 1536] -> [1, 4, 2, 512, 1536]. */
export type MaskRunner = (magnitude: Float32Array) => Promise<Float32Array>;

export interface SpleeterOptions {
  /** The planes' stem order (the caller's; Spleeter's own is SPLEETER_STEMS). */
  order: readonly string[];
  onProgress?: (done: number, total: number) => void;
  isCancelled?: () => boolean;
}

export function frameCount(samples: number): number {
  return Math.ceil((samples + FRAME_LENGTH) / FRAME_STEP);
}

export function segmentCount(samples: number): number {
  return Math.max(1, Math.ceil(frameCount(samples) / SEGMENT_FRAMES));
}

/** `tf.signal.hann_window(n, periodic=True)`. */
export function spleeterWindow(size = FRAME_LENGTH): Float64Array {
  const window = new Float64Array(size);
  for (let index = 0; index < size; index += 1) window[index] = 0.5 - 0.5 * Math.cos((2 * Math.PI * index) / size);
  return window;
}

const MAGNITUDE_PLANE = SEGMENT_FRAMES * MODEL_BINS;

/** Separate a stereo 44.1 kHz window. Returns stem-major planar channels in `options.order`. */
export async function separateSpleeter(
  left: Float32Array,
  right: Float32Array,
  runMasks: MaskRunner,
  options: SpleeterOptions,
): Promise<Float32Array[]> {
  const samples = left.length;
  if (right.length !== samples) throw new Error('Both channels of a window must be the same length.');
  const placed = options.order.map((name) => SPLEETER_STEMS.indexOf(name as (typeof SPLEETER_STEMS)[number]));
  if (placed.some((index) => index < 0) || new Set(placed).size !== SPLEETER_STEMS.length || placed.length !== SPLEETER_STEMS.length) {
    throw new Error('Spleeter makes vocals, drums, bass and other; the order must name each once.');
  }
  const frames = frameCount(samples);
  const segments = segmentCount(samples);
  const window = spleeterWindow();
  const forward = new RealFft(FRAME_LENGTH);
  const inverse = new ComplexFft(FRAME_LENGTH);
  const channels = [left, right];
  // per stem in Spleeter's order, per channel
  const out = SPLEETER_STEMS.map(() => [new Float32Array(samples), new Float32Array(samples)]);
  const frame = new Float64Array(FRAME_LENGTH);
  const zRe = new Float64Array(FRAME_LENGTH);
  const zIm = new Float64Array(FRAME_LENGTH);
  // one segment's spectrum, [channel][frame][bin]
  const specRe = [new Float64Array(SEGMENT_FRAMES * BINS), new Float64Array(SEGMENT_FRAMES * BINS)];
  const specIm = [new Float64Array(SEGMENT_FRAMES * BINS), new Float64Array(SEGMENT_FRAMES * BINS)];
  const binRe = new Float64Array(BINS);
  const binIm = new Float64Array(BINS);
  options.onProgress?.(0, segments);
  for (let segment = 0; segment < segments; segment += 1) {
    if (options.isCancelled?.()) throw new SeparationCancelled();
    const first = segment * SEGMENT_FRAMES;
    const count = Math.min(SEGMENT_FRAMES, frames - first);
    const magnitude = new Float32Array(2 * MAGNITUDE_PLANE);
    for (let channel = 0; channel < 2; channel += 1) {
      const signal = channels[channel];
      for (let local = 0; local < count; local += 1) {
        const start = (first + local) * FRAME_STEP - FRAME_LENGTH;
        for (let n = 0; n < FRAME_LENGTH; n += 1) {
          const at = start + n;
          frame[n] = at >= 0 && at < samples ? signal[at] * window[n] : 0;
        }
        forward.forward(frame, binRe, binIm);
        specRe[channel].set(binRe, local * BINS);
        specIm[channel].set(binIm, local * BINS);
        const row = channel * MAGNITUDE_PLANE + local * MODEL_BINS;
        for (let bin = 0; bin < MODEL_BINS; bin += 1) magnitude[row + bin] = Math.hypot(binRe[bin], binIm[bin]);
      }
    }
    const masks = await runMasks(magnitude);
    if (masks.length !== SPLEETER_STEMS.length * 2 * MAGNITUDE_PLANE) {
      throw new Error('The stem model returned masks of the wrong size.');
    }
    for (let stem = 0; stem < SPLEETER_STEMS.length; stem += 1) {
      for (let local = 0; local < count; local += 1) {
        // both channels of this stem's frame through one complex inverse: left real, right imaginary
        zRe.fill(0);
        zIm.fill(0);
        for (let bin = 0; bin < MODEL_BINS; bin += 1) {
          const maskL = masks[(stem * 2) * MAGNITUDE_PLANE + local * MODEL_BINS + bin];
          const maskR = masks[(stem * 2 + 1) * MAGNITUDE_PLANE + local * MODEL_BINS + bin];
          const lRe = specRe[0][local * BINS + bin] * maskL;
          const lIm = specIm[0][local * BINS + bin] * maskL;
          const rRe = specRe[1][local * BINS + bin] * maskR;
          const rIm = specIm[1][local * BINS + bin] * maskR;
          zRe[bin] += lRe - rIm;
          zIm[bin] += lIm + rRe;
          if (bin > 0) {
            // the conjugate half: conj(L) + i conj(R)
            const mirror = FRAME_LENGTH - bin;
            zRe[mirror] += lRe + rIm;
            zIm[mirror] += -lIm + rRe;
          }
        }
        inverse.transform(zRe, zIm, true);
        const start = (first + local) * FRAME_STEP - FRAME_LENGTH;
        const [outL, outR] = out[stem];
        const from = Math.max(0, -start);
        const to = Math.min(FRAME_LENGTH, samples - start);
        for (let n = from; n < to; n += 1) {
          const weight = window[n] * WINDOW_COMPENSATION;
          outL[start + n] += zRe[n] * weight;
          outR[start + n] += zIm[n] * weight;
        }
      }
    }
    options.onProgress?.(segment + 1, segments);
  }
  // `other` carries what the masks leave, so the stems add up to the mix
  const otherIndex = SPLEETER_STEMS.indexOf('other');
  for (let channel = 0; channel < 2; channel += 1) {
    const mix = channels[channel];
    const other = out[otherIndex][channel];
    for (let n = 0; n < samples; n += 1) {
      let sum = 0;
      for (let stem = 0; stem < SPLEETER_STEMS.length; stem += 1) sum += out[stem][channel][n];
      other[n] += mix[n] - sum;
    }
  }
  const planes: Float32Array[] = [];
  for (const index of placed) planes.push(out[index][0], out[index][1]);
  return planes;
}
