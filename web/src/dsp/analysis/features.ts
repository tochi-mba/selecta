/** Bar-level features: an exact port of `src/selecta/analysis/features.py::extract`.
 *
 * One STFT (2048-sample centred Hann frames every 512 samples at 22,050 Hz) feeds everything:
 * a 64-band mel spectrogram in dB and its 20 MFCCs, chroma, the frame level in dB, the share of
 * power below 200 Hz, spectral flux and the spectral centroid. Each is averaged per bar between
 * the bar times, and four of them make the bar energy. The sections come from the bar features
 * (`sections.ts`).
 *
 * Python keeps the STFT in memory; here it is streamed twice instead (chroma needs the tuning,
 * which needs every frame first), so a long song never holds its whole spectrogram. Work: two
 * 2048-point real FFTs per 512 samples, a sparse mel pass and a 12 by 1025 chroma projection.
 */

import { chromaFilterbank, chromaFrame, PeakCollector } from './chroma';
import { PowerFrames, stftFrameCount } from './fftPlan';
import { applyFilterbank, dctOrtho, dctTable, melFilterbank, powerToDbInPlace, type SparseFilterbank } from './mel';
import { mean, percentile } from './numeric';
import { findSections, type Section } from './sections';

export const N_FFT = 2048;
export const HOP = 512;
export const FEATURE_SR = 22050;
export const N_MELS = 64;
export const N_MFCC = 20;

const f32 = Math.fround;

export interface SongFeatures {
  /** bars x 12, row-major. */
  chromaBars: Float64Array;
  /** bars x 20, row-major. */
  mfccBars: Float64Array;
  energyBars: Float64Array;
  rmsDbBars: Float64Array;
  lowShareBars: Float64Array;
  onsetDensityBars: Float64Array;
  timbre: Float64Array;
  chromaProfile: Float32Array;
  energy: number;
  sections: Section[];
  bars: number;
  /** bars x 32 (16 low steps + 16 high steps), matching Python `features.rhythm_bars`. */
  patternBars?: Float32Array;
  /** bars, off-beat swing ratio in [0.4, 0.7], matching Python `features.rhythm_bars`. */
  swingBars?: Float32Array;
  /** bars, estimated vocal presence in [0, 1]. */
  vocalBars?: Float32Array;
  /** bars, tonal clarity in [0, 1]. */
  keynessBars?: Float32Array;
  /** bars, spectral centroid in Hz. */
  centroidBars?: Float32Array;
  /** bars, sub-bass share (<90 Hz vs <200 Hz) in [0, 1]. */
  subBassBars?: Float32Array;
  /** bars, bass against the middle in dB (Python `features.tone_bars`). */
  toneLowBars?: Float32Array;
  /** bars, treble against the middle in dB. */
  toneHighBars?: Float32Array;
}

/** The frame-level values `extract` averages per bar, kept for the stage fixtures. */
export interface FrameFeatures {
  frames: number;
  tuning: number;
  /** frames x 12 and frames x 20, row-major, float32 as librosa gives them. */
  chroma: Float32Array;
  mfcc: Float32Array;
  logMel: Float32Array;
  powerSum: Float32Array;
  rmsDb: Float32Array;
  lowShare: Float32Array;
  flux: Float32Array;
  centroid: Float64Array;
  lowBandDb?: Float32Array;
  highBandDb?: Float32Array;
  subShare?: Float32Array;
  vocalRatio?: Float32Array;
  vocalTonality?: Float32Array;
  vocalEnvDb?: Float32Array;
  /** Each frame's power below 200 Hz, from 200 Hz to 2.5 kHz and from 2.5 kHz up, summed in
   * float64 as `tone_bars` sums them. */
  lowPower?: Float64Array;
  midPower?: Float64Array;
  highPower?: Float64Array;
}

let melBank: SparseFilterbank | null = null;

/** Everything `extract` computes per frame. */
export function frameFeatures(mono22k: Float32Array): FrameFeatures {
  melBank ??= melFilterbank(FEATURE_SR, N_FFT, N_MELS);
  const frames = stftFrameCount(mono22k.length, HOP);
  const stft = new PowerFrames(N_FFT, HOP);
  const bins = stft.fft.bins;
  const power = new Float32Array(bins);
  const peaks = new PeakCollector(FEATURE_SR, bins);
  const logMel = new Float32Array(frames * N_MELS);
  const powerSum = new Float32Array(frames);
  const rmsDb = new Float32Array(frames);
  const lowShare = new Float32Array(frames);
  const centroid = new Float64Array(frames);
  const lowBandDb = new Float32Array(frames);
  const highBandDb = new Float32Array(frames);
  const subShare = new Float32Array(frames);
  const vocalRatio = new Float32Array(frames);
  const vocalTonality = new Float32Array(frames);
  const vocalEnvDb = new Float32Array(frames);
  const lowPower = new Float64Array(frames);
  const midPower = new Float64Array(frames);
  const highPower = new Float64Array(frames);
  const subBins = Math.ceil((90 * N_FFT) / FEATURE_SR);
  const lowBins = Math.ceil((200 * N_FFT) / FEATURE_SR); // bins below 200 Hz
  const highBinStart = Math.ceil((2500 * N_FFT) / FEATURE_SR); // bins >= 2500 Hz
  const vocalLoBin = Math.ceil((300 * N_FFT) / FEATURE_SR);
  const vocalHiBin = Math.min(bins - 1, Math.floor((3400 * N_FFT) / FEATURE_SR));
  const vocalBinCount = Math.max(1, vocalHiBin - vocalLoBin + 1);
  for (let frame = 0; frame < frames; frame += 1) {
    stft.power(mono22k, frame, power);
    applyFilterbank(melBank, power, logMel, frame * N_MELS);
    let total = 0;
    let low = 0;
    let sub = 0;
    let high = 0;
    let middle = 0;
    let vocalSum = 0;
    let vocalLogSum = 0;
    let weighted = 0;
    for (let bin = 0; bin < bins; bin += 1) {
      const p = power[bin];
      total += p;
      if (bin < lowBins) {
        low += p;
        if (bin < subBins) sub += p;
      }
      if (bin >= highBinStart) high += p;
      else if (bin >= lowBins) middle += p;
      if (bin >= vocalLoBin && bin <= vocalHiBin) {
        vocalSum += p;
        vocalLogSum += Math.log(Math.max(p, 1e-12));
      }
      weighted += ((bin * FEATURE_SR) / N_FFT) * p;
    }
    const sum = f32(total);
    powerSum[frame] = sum;
    rmsDb[frame] = f32(10 * f32(Math.log10(f32(Math.max(f32(sum / N_FFT), 1e-10)))));
    lowShare[frame] = f32(f32(low) / f32(Math.max(sum, 1e-10)));
    centroid[frame] = weighted / Math.max(sum, 1e-10);
    lowBandDb[frame] = 10 * Math.log10(Math.max(low, 1e-10));
    highBandDb[frame] = 10 * Math.log10(Math.max(high, 1e-10));
    subShare[frame] = Math.min(Math.max(sub / Math.max(low, 1e-10), 0), 1);
    vocalRatio[frame] = vocalSum / Math.max(total, 1e-10);
    const arithMean = Math.max(vocalSum / vocalBinCount, 1e-12);
    vocalTonality[frame] = Math.min(Math.max(1 - Math.exp(vocalLogSum / vocalBinCount) / arithMean, 0), 1);
    vocalEnvDb[frame] = 10 * Math.log10(Math.max(vocalSum, 1e-10));
    lowPower[frame] = low;
    midPower[frame] = middle;
    highPower[frame] = high;
    peaks.add(power);
  }
  powerToDbInPlace(logMel, 80);

  const table = dctTable(N_MELS, N_MFCC);
  const mfcc = new Float32Array(frames * N_MFCC);
  const flux = new Float32Array(frames);
  for (let frame = 0; frame < frames; frame += 1) {
    dctOrtho(logMel, frame * N_MELS, N_MELS, N_MFCC, table, mfcc, frame * N_MFCC);
    // the rise from the previous frame (the first frame is compared with itself)
    const previous = (frame === 0 ? 0 : frame - 1) * N_MELS;
    let rises = 0;
    for (let band = 0; band < N_MELS; band += 1) {
      const rise = f32(logMel[frame * N_MELS + band] - logMel[previous + band]);
      rises += rise > 0 ? rise : 0;
    }
    flux[frame] = f32(rises / N_MELS);
  }

  const tuning = peaks.tuning();
  const bank = chromaFilterbank(FEATURE_SR, N_FFT, tuning);
  const chroma = new Float32Array(frames * 12);
  for (let frame = 0; frame < frames; frame += 1) {
    stft.power(mono22k, frame, power);
    chromaFrame(bank, power, chroma, frame * 12);
  }
  return {
    frames, tuning, chroma, mfcc, logMel, powerSum, rmsDb, lowShare, flux, centroid,
    lowBandDb, highBandDb, subShare, vocalRatio, vocalTonality, vocalEnvDb, lowPower, midPower, highPower,
  };
}

/** librosa.time_to_frames of the bar times and the song's end. */
export function barFrames(barTimes: Float64Array, duration: number): Int32Array {
  const edges = new Int32Array(barTimes.length + 1);
  for (let k = 0; k <= barTimes.length; k += 1) {
    const time = k < barTimes.length ? barTimes[k] : duration;
    edges[k] = Math.floor(Math.trunc(time * FEATURE_SR) / HOP);
  }
  return edges;
}

/** `_aggregate`: each row's mean between successive frame edges, through a running sum taken in
 * the values' own precision (float32 for librosa's arrays, as numpy's cumsum takes it). */
export function aggregate(values: ArrayLike<number>, rows: number, frames: number, edges: Int32Array, float32: boolean): Float64Array {
  const bars = edges.length - 1;
  const out = new Float64Array(rows * bars);
  const running = new Float64Array(frames + 1);
  for (let row = 0; row < rows; row += 1) {
    let sum = 0;
    running[0] = 0;
    for (let frame = 0; frame < frames; frame += 1) {
      sum = float32 ? f32(sum + values[frame * rows + row]) : sum + values[frame * rows + row];
      running[frame + 1] = sum;
    }
    for (let bar = 0; bar < bars; bar += 1) {
      const loClipped = Math.min(Math.max(edges[bar], 0), frames);
      const hiClipped = Math.min(Math.max(edges[bar + 1], 0), frames);
      const hi = Math.min(Math.max(hiClipped, loClipped + 1), frames);
      const lo = Math.min(loClipped, hi - 1);
      out[bar * rows + row] = (running[hi] - running[lo]) / (hi - lo);
    }
  }
  return out;
}

/** `_scale`; `span` is high minus low in the precision Python takes it (float32 for the level). */
function scale(value: number, low: number, span: number): number {
  return Math.min(Math.max((value - low) / span, 0), 1);
}

/** `extract(mono_22k, bar_times, duration)`. */
export function extractFeatures(mono22k: Float32Array, barTimes: Float64Array, duration: number, frames = frameFeatures(mono22k)): SongFeatures {
  const count = frames.frames;
  const edges = barFrames(barTimes, duration);
  const bars = edges.length - 1;
  const chromaRaw = aggregate(frames.chroma, 12, count, edges, true);
  const chromaBars = new Float64Array(bars * 12);
  for (let bar = 0; bar < bars; bar += 1) {
    let top = 0;
    for (let c = 0; c < 12; c += 1) top = Math.max(top, chromaRaw[bar * 12 + c]);
    const divisor = Math.max(top, 1e-6);
    for (let c = 0; c < 12; c += 1) chromaBars[bar * 12 + c] = chromaRaw[bar * 12 + c] / divisor;
  }
  const mfccBars = aggregate(frames.mfcc, N_MFCC, count, edges, true);
  const rmsDbBars = aggregate(frames.rmsDb, 1, count, edges, true);
  const lowShareBars = aggregate(frames.lowShare, 1, count, edges, true);
  const fluxBars = aggregate(frames.flux, 1, count, edges, true);
  const brightBars = aggregate(frames.centroid, 1, count, edges, false);

  const low = f32(percentile(frames.rmsDb, 5, true) - 3);
  const high = f32(percentile(frames.rmsDb, 99, true) + 1);
  const energyBars = new Float64Array(bars);
  for (let bar = 0; bar < bars; bar += 1) {
    energyBars[bar] =
      0.45 * scale(rmsDbBars[bar], low, f32(high - low)) +
      0.3 * scale(fluxBars[bar], 0.5, 6.0 - 0.5) +
      0.15 * scale(brightBars[bar], 800.0, 4000.0 - 800.0) +
      0.1 * scale(lowShareBars[bar], 0.05, 0.5 - 0.05);
  }
  const sorted = Float64Array.from(energyBars).sort();
  const top = sorted.subarray(sorted.length - Math.max(1, Math.floor(sorted.length / 2)));
  const energy = mean(top);

  // timbre: MFCC 1..13 means and spreads, then mean centroid, low share and flux
  const timbre = new Float64Array(29);
  for (let coefficient = 1; coefficient < 14; coefficient += 1) {
    let total = 0;
    for (let frame = 0; frame < count; frame += 1) total += frames.mfcc[frame * N_MFCC + coefficient];
    const centre = f32(total / count);
    let squares = 0;
    for (let frame = 0; frame < count; frame += 1) {
      const offset = f32(frames.mfcc[frame * N_MFCC + coefficient] - centre);
      squares += offset * offset;
    }
    timbre[coefficient - 1] = centre;
    timbre[coefficient + 12] = f32(Math.sqrt(f32(squares / count)));
  }
  timbre[26] = mean(frames.centroid);
  timbre[27] = f32(mean(frames.lowShare));
  timbre[28] = f32(mean(frames.flux));

  const chromaProfile = new Float32Array(12);
  for (let c = 0; c < 12; c += 1) {
    let total = 0;
    for (let frame = 0; frame < count; frame += 1) total += frames.chroma[frame * 12 + c];
    chromaProfile[c] = total / count;
  }

  const features: SongFeatures = {
    chromaBars, mfccBars, energyBars, rmsDbBars, lowShareBars, onsetDensityBars: fluxBars,
    timbre, chromaProfile, energy, sections: [], bars,
  };
  features.sections = findSections(features);
  // Extra rhythm, vocal, keyness, brightness, and sub-bass bar arrays (parity with Python)
  if (frames.lowBandDb && frames.highBandDb) {
    const rhythm = rhythmBars(frames.lowBandDb, frames.highBandDb, barTimes, duration, 4);
    features.patternBars = rhythm.patternBars;
    features.swingBars = rhythm.swingBars;
  }
  if (frames.vocalRatio && frames.vocalTonality && frames.vocalEnvDb) {
    features.vocalBars = vocalActivityBars(frames.vocalRatio, frames.vocalTonality, frames.vocalEnvDb, edges, count);
  }
  features.keynessBars = keynessFromChroma(chromaBars, bars);
  features.centroidBars = Float32Array.from(brightBars, (v) => Math.min(Math.max(v, 0), FEATURE_SR));
  if (frames.subShare) {
    const subAgg = aggregate(frames.subShare, 1, count, edges, true);
    features.subBassBars = Float32Array.from(subAgg, (v) => Math.min(Math.max(v, 0), 1));
  }
  if (frames.lowPower && frames.midPower && frames.highPower) {
    const tone = toneBars(frames.lowPower, frames.midPower, frames.highPower, edges, count);
    features.toneLowBars = tone.low;
    features.toneHighBars = tone.high;
  }
  return features;
}

/** Python `features.TONE_DB_RANGE`: every tone number is held within it. */
export const TONE_DB_RANGE: readonly [number, number] = [-40, 40];
const TONE_FLOOR = 1e-10;

/** Port of Python `features.tone_bars`: each bar's bass (below 200 Hz) and treble (2.5 kHz up)
 * against its middle (200 Hz to 2.5 kHz), in dB, from the bar's mean power in each band. A silent
 * bar reads 0 dB. These are the renderer's own three bands (`render/filters.ts`). */
export function toneBars(
  lowPower: Float64Array,
  midPower: Float64Array,
  highPower: Float64Array,
  edges: Int32Array,
  frameCount: number,
): { low: Float32Array; high: Float32Array } {
  const low = aggregate(lowPower, 1, frameCount, edges, false);
  const mid = aggregate(midPower, 1, frameCount, edges, false);
  const high = aggregate(highPower, 1, frameCount, edges, false);
  const [floor, ceiling] = TONE_DB_RANGE;
  const ratio = (top: number, under: number) =>
    Math.min(Math.max(10 * Math.log10(Math.max(top, TONE_FLOOR) / Math.max(under, TONE_FLOOR)), floor), ceiling);
  return {
    low: Float32Array.from(low, (value, bar) => ratio(value, mid[bar])),
    high: Float32Array.from(high, (value, bar) => ratio(value, mid[bar])),
  };
}

const PATTERN_STEPS = 16;
const SWING_LOW = 0.4;
const SWING_HIGH = 0.7;
const SWING_PHASES = 48;
const ONSET_LEAD_SECONDS = 0.03;
const QUIET_OFFBEAT = 0.1;

function bandOnsets(levelDb: Float32Array): Float32Array {
  const out = new Float32Array(levelDb.length);
  for (let i = 1; i < levelDb.length; i += 1) {
    const rise = levelDb[i] - levelDb[i - 1];
    out[i] = rise > 0 ? rise : 0;
  }
  return out;
}

/** Port of Python `features.rhythm_bars`: 16-step low+high onset grid and off-beat swing per bar. */
export function rhythmBars(
  lowBandDb: Float32Array,
  highBandDb: Float32Array,
  barTimes: Float64Array,
  duration: number,
  beatsPerBar = 4,
): { patternBars: Float32Array; swingBars: Float32Array } {
  const lowOn = bandOnsets(lowBandDb);
  const highOn = bandOnsets(highBandDb);
  const bands = [lowOn, highOn];
  const frameSeconds = HOP / FEATURE_SR;
  const lead = ONSET_LEAD_SECONDS / frameSeconds;
  const frameCount = lowBandDb.length;
  const bars = barTimes.length;
  const patterns = new Float32Array(bars * 2 * PATTERN_STEPS);
  const swing = new Float32Array(bars);
  swing.fill(0.5);
  const beats = Math.max(beatsPerBar, 1);

  const interpAt = (arr: Float32Array, x: number): number => {
    if (x <= 0) return arr[0] ?? 0;
    if (x >= arr.length - 1) return arr[arr.length - 1] ?? 0;
    const lo = Math.floor(x);
    return arr[lo] + (arr[lo + 1] - arr[lo]) * (x - lo);
  };

  for (let bar = 0; bar < bars; bar += 1) {
    const start = barTimes[bar];
    const end = bar + 1 < bars ? barTimes[bar + 1] : duration;
    const step = (end - start) / PATTERN_STEPS;
    if (!(step > frameSeconds * 0.5)) continue;
    for (let b = 0; b < 2; b += 1) {
      const onsets = bands[b];
      let peak = 0;
      const row = new Float32Array(PATTERN_STEPS);
      for (let k = 0; k < PATTERN_STEPS; k += 1) {
        const centre = start + k * step;
        const lo = Math.max(Math.floor((centre - step / 2) / frameSeconds - lead), 0);
        const hi = Math.min(Math.ceil((centre + step / 2) / frameSeconds - lead), frameCount);
        let best = 0;
        for (let f = lo; f < hi; f += 1) if (onsets[f] > best) best = onsets[f];
        row[k] = best;
        if (best > peak) peak = best;
      }
      if (peak > 1e-6) {
        const offset = bar * 2 * PATTERN_STEPS + b * PATTERN_STEPS;
        for (let k = 0; k < PATTERN_STEPS; k += 1) patterns[offset + k] = Math.min(Math.max(row[k] / peak, 0), 1);
      }
    }
    const beatLen = (end - start) / beats;
    const profile = new Float64Array(SWING_PHASES);
    let top = 0;
    for (let p = 0; p < SWING_PHASES; p += 1) {
      const phase = p / SWING_PHASES;
      let sum = 0;
      for (let bt = 0; bt < beats; bt += 1) {
        const t = start + beatLen * (bt + phase);
        sum += interpAt(highOn, t / frameSeconds - lead);
      }
      profile[p] = sum / beats;
      if (profile[p] > top) top = profile[p];
    }
    if (top > 1e-6) {
      let bestPhase = -1;
      let bestVal = -1;
      for (let p = 0; p < SWING_PHASES; p += 1) {
        const phase = p / SWING_PHASES;
        if (phase < SWING_LOW || phase > SWING_HIGH) continue;
        const prev = profile[(p - 1 + SWING_PHASES) % SWING_PHASES];
        const next = profile[(p + 1) % SWING_PHASES];
        if (profile[p] >= prev && profile[p] >= next && profile[p] > bestVal) {
          bestVal = profile[p];
          bestPhase = phase;
        }
      }
      if (bestPhase >= 0 && bestVal >= QUIET_OFFBEAT * top) {
        swing[bar] = Math.min(Math.max(bestPhase, SWING_LOW), SWING_HIGH);
      }
    }
  }
  return { patternBars: patterns, swingBars: swing };
}

/** Fast per-bar vocal-activity probability in [0, 1] matching Python `vocal_activity_bars`. */
export function vocalActivityBars(
  vocalRatio: Float32Array,
  vocalTonality: Float32Array,
  vocalEnvDb: Float32Array,
  edges: Int32Array,
  frameCount: number,
): Float32Array {
  const bars = edges.length - 1;
  const out = new Float32Array(bars);
  const frameRate = FEATURE_SR / HOP;
  for (let bar = 0; bar < bars; bar += 1) {
    const lo = Math.min(Math.max(edges[bar], 0), frameCount);
    const hi = Math.min(Math.max(edges[bar + 1], lo + 1), frameCount);
    const n = hi - lo;
    if (n < 4) continue;
    let rSum = 0;
    let tSum = 0;
    let eSum = 0;
    for (let f = lo; f < hi; f += 1) {
      rSum += vocalRatio[f];
      tSum += vocalTonality[f];
      eSum += vocalEnvDb[f];
    }
    const r = rSum / n;
    const t = tSum / n;
    const eMean = eSum / n;
    // Direct DFT power on modulation frequencies (short bar ~70-100 frames)
    let syllabic = 0;
    let allMod = 1e-9;
    const half = Math.floor(n / 2);
    for (let k = 1; k <= half; k += 1) {
      let re = 0;
      let im = 0;
      const w = (-2 * Math.PI * k) / n;
      for (let i = 0; i < n; i += 1) {
        const val = vocalEnvDb[lo + i] - eMean;
        re += val * Math.cos(w * i);
        im += val * Math.sin(w * i);
      }
      const pwr = re * re + im * im;
      allMod += pwr;
      const freq = (k * frameRate) / n;
      if (freq >= 2.5 && freq <= 7.5) syllabic += pwr;
    }
    const modShare = Math.min((syllabic / allMod) * 2.0, 1.0);
    const rScaled = Math.min(Math.max((r - 0.16) / (0.62 - 0.16), 0), 1);
    out[bar] = Math.min(Math.max(rScaled * (0.45 + 0.55 * t) * (0.40 + 0.60 * modShare), 0), 1);
  }
  return out;
}

/** Per-bar tonal clarity in [0, 1], matching Python `key.keyness_from_chroma`. */
export function keynessFromChroma(chromaBars: ArrayLike<number>, bars: number): Float32Array {
  const out = new Float32Array(bars);
  const log12 = Math.log(12);
  for (let bar = 0; bar < bars; bar += 1) {
    let total = 0;
    for (let c = 0; c < 12; c += 1) total += Math.max(chromaBars[bar * 12 + c], 0);
    let entropy = 0;
    for (let c = 0; c < 12; c += 1) {
      const p = total > 1e-9 ? Math.max(chromaBars[bar * 12 + c], 0) / total : 1 / 12;
      entropy -= p * Math.log(Math.max(p, 1e-12));
    }
    const raw = Math.min(Math.max(1 - entropy / log12, 0), 1);
    out[bar] = Math.min(Math.max(raw * 1.65, 0), 1);
  }
  return out;
}
