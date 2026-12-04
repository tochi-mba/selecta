/** The renderer's last stage, `dsp.limit`, and the audit's true peak, in src/selecta/render/dsp.py
 * and src/selecta/audit/checks.py.
 *
 * Both read peaks between samples from a four-times upsample. Python uses soxr at quality "HQ",
 * which has no browser port; this uses the analysis resampler (analysis/resample.ts, the same
 * Kaiser-windowed sinc the device-analysis fixtures use), worked out one input sample at a time
 * so the upsampled signal is never held. The fixtures measure what that choice changes.
 *
 * The limiter and the audit share one true-peak envelope (engine audit D10): `limitMeasured`
 * hands back the envelope of the clip it returns, measured again only around the samples its gain
 * changed, and the renderer passes the clip's true peak on to the audit (`Rendered.truePeakDb`).
 *
 * A clip is limited only where it mixes (audit C12, limitSpan.ts): with a `span`, only peaks
 * inside it are held down, the gain is exactly 1 from one window beyond it and on the clip's first
 * and last `edge` samples, eased in over one window after them (`dsp.limit`), and only the span is
 * measured.
 */

import { resamplePlan } from '../analysis/resample';
import type { Channels } from './filters';
import { f32 } from './npy';
import { SAMPLE_RATE } from './script';

const UPSAMPLE = 4;

/** For each input sample, the largest of the four upsampled values in any channel (float32), as
 * `true_peaks` reshapes and takes the maximum. Only samples `from` to `to` are measured into `out`;
 * the rest of `out` is left as it was. */
export function truePeaks(audio: Channels, from = 0, to = audio[0].length, out = new Float32Array(audio[0].length)): Float32Array {
  const plan = resamplePlan(SAMPLE_RATE, SAMPLE_RATE * UPSAMPLE);
  const { reach, taps } = plan;
  const width = 2 * reach + 1;
  const length = audio[0].length;
  out.fill(0, from, to);
  for (const channel of audio) {
    for (let base = from; base < to; base += 1) {
      let largest = out[base];
      const first = base - reach;
      for (let phase = 0; phase < UPSAMPLE; phase += 1) {
        const row = phase * width;
        let total = 0;
        if (first >= 0 && base + reach < length) {
          for (let column = 0; column < width; column += 1) total += taps[row + column] * channel[first + column];
        } else {
          for (let column = 0; column < width; column += 1) {
            const at = first + column;
            total += taps[row + column] * (at >= 0 && at < length ? channel[at] : 0);
          }
        }
        const value = Math.abs(f32(total));
        if (value > largest) largest = value;
      }
      out[base] = largest;
    }
  }
  return out;
}

/** The true peak in dBTP (`true_peak_db`). */
export function truePeakDb(audio: Channels): number {
  return peaksDb(truePeaks(audio));
}

/** The true peak in dBTP of an envelope `truePeaks` made. */
export function peaksDb(peaks: Float32Array): number {
  let largest = 0;
  for (const value of peaks) if (value > largest) largest = value;
  return 20 * Math.log10(Math.max(largest, 1e-9));
}

/** scipy.ndimage.minimum_filter1d(values, size, mode="nearest") for odd `size`, by a running
 * window of candidates (exact: a minimum has no rounding). */
export function minimumFilter(values: Float32Array, size: number): Float32Array {
  const n = values.length;
  const half = size >> 1;
  const out = new Float32Array(n);
  const queue = new Int32Array(n + size);
  let head = 0;
  let tail = 0;
  // the input extended by its edge values: position k holds values[k - half], clipped
  const at = (k: number): number => values[Math.min(n - 1, Math.max(0, k - half))];
  for (let k = 0; k < n + size - 1; k += 1) {
    const value = at(k);
    while (tail > head && at(queue[tail - 1]) >= value) tail -= 1;
    queue[tail] = k;
    tail += 1;
    const i = k - (size - 1);
    if (i >= 0) {
      while (queue[head] < i) head += 1;
      out[i] = at(queue[head]);
    }
  }
  return out;
}

/** scipy.ndimage.uniform_filter1d(values, size, mode="nearest") on float32: scipy's running
 * double sum (each step adds the difference over the size), stored as float32. */
export function uniformFilter(values: Float32Array, size: number): Float32Array {
  const n = values.length;
  const before = size >> 1;
  const at = (k: number): number => values[Math.min(n - 1, Math.max(0, k - before))];
  const out = new Float32Array(n);
  let total = 0;
  for (let k = 0; k < size; k += 1) total += at(k);
  total /= size;
  out[0] = total;
  for (let index = 1; index < n; index += 1) {
    total += (at(index + size - 1) - at(index - 1)) / size;
    out[index] = total;
  }
  return out;
}

/** Where `limit` may act (limitSpan.ts): `span` is [first sample, one past the last], and the
 * gain is exactly 1 on the first and last `edge` samples. */
export interface LimitOptions {
  span?: readonly [number, number];
  edge?: number;
}

/** The samples a limiter with these options reads peaks for: the span, clipped; the whole clip
 * without one. */
function spanOf(n: number, options: LimitOptions): [number, number] {
  const { span } = options;
  if (!span) return [0, n];
  const lo = Math.max(0, Math.min(n, span[0]));
  return [lo, Math.max(lo, Math.max(0, Math.min(n, span[1])))];
}

/** `limit`: a look-ahead limiter that leaves anything under the ceiling sample-identical.
 * Returns the input itself when nothing needs to change. */
export function limit(audio: Channels, ceilingDb = -1.1, releaseMs = 80, options: LimitOptions = {}): Channels {
  const [lo, hi] = spanOf(audio[0].length, options);
  const gain = limiterGain(audio, truePeaks(audio, lo, hi), ceilingDb, releaseMs, options);
  return gain === null ? audio : gained(audio, gain);
}

/** `limit`, and the true-peak envelope of the clip it returns: the input's own where the gain left
 * every sample a base reads untouched, measured again only around the samples it changed, so the
 * envelope is exactly `truePeaks` of the returned clip without measuring the whole clip twice. */
export function limitMeasured(audio: Channels, ceilingDb = -1.1, releaseMs = 80, options: LimitOptions = {}): { audio: Channels; peaks: Float32Array } {
  // with a span, only the span is measured: the envelope is exact there (and around every changed
  // sample), and 0 elsewhere
  const [lo, hi] = spanOf(audio[0].length, options);
  const peaks = truePeaks(audio, lo, hi);
  const gain = limiterGain(audio, peaks, ceilingDb, releaseMs, options);
  if (gain === null) return { audio, peaks };
  const out = gained(audio, gain);
  const { reach } = resamplePlan(SAMPLE_RATE, SAMPLE_RATE * UPSAMPLE);
  const n = audio[0].length;
  const measured = Float32Array.from(peaks);
  // a base reads the samples within `reach` of it: measure again every base near a changed sample
  let runFrom = -1;
  let runTo = -1;
  for (let index = 0; index < n; index += 1) {
    let changed = false;
    for (let c = 0; c < out.length && !changed; c += 1) changed = out[c][index] !== audio[c][index];
    if (!changed) continue;
    const from = Math.max(0, index - reach);
    const to = Math.min(n, index + reach + 1);
    if (from > runTo) {
      if (runTo > runFrom) truePeaks(out, runFrom, runTo, measured);
      runFrom = from;
    }
    runTo = to;
  }
  if (runTo > runFrom) truePeaks(out, runFrom, runTo, measured);
  return { audio: out, peaks: measured };
}

/** The limiter's gain for each sample, or null when every sample is under the ceiling already.
 * With a span, `peak` need only hold the span's samples. */
function limiterGain(audio: Channels, peak: Float32Array, ceilingDb: number, releaseMs: number, options: LimitOptions = {}): Float32Array | null {
  const ceiling = f32(10 ** (ceilingDb / 20));
  const n = audio[0].length;
  const [lo, hi] = spanOf(n, options);
  const floor = f32(1e-9);
  const needed = new Float32Array(n);
  let smallest = Infinity;
  for (let index = 0; index < n; index += 1) {
    if (index < lo || index >= hi) {
      needed[index] = 1;
    } else {
      let value = peak[index];
      for (const channel of audio) value = Math.max(value, Math.abs(channel[index]));
      needed[index] = Math.min(1, f32(ceiling / Math.max(value, floor)));
    }
    if (needed[index] < smallest) smallest = needed[index];
  }
  if (n === 0 || smallest >= 1) return null;
  const hold = Math.max(3, Math.trunc((releaseMs / 1000) * SAMPLE_RATE)) | 1;
  const smooth = uniformFilter(minimumFilter(needed, hold), hold);
  const gain = Float32Array.from(smooth, (value, index) => Math.min(value, needed[index]));
  if (!options.span) return gain;
  const edge = options.edge ?? 0;
  for (let index = 0; index < n; index += 1) {
    // exactly 1 a window beyond the span, and on the clip's ends, eased in over a window
    if (index < lo - hold || index >= hi + hold) gain[index] = 1;
    const ease = Math.min(1, Math.max(0, Math.min(index - edge, n - 1 - edge - index) / hold));
    if (ease < 1) gain[index] = f32(1 - (1 - gain[index]) * ease);
  }
  return gain;
}

function gained(audio: Channels, gain: Float32Array): Channels {
  return audio.map((channel) => {
    const out = new Float32Array(channel.length);
    for (let index = 0; index < channel.length; index += 1) out[index] = f32(channel[index] * gain[index]);
    return out;
  });
}
