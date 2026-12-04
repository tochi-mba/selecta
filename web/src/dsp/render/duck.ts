/** The kick-keyed low duck as the browser renderer plays it: the twin of src/selecta/render/duck.py
 * (`render.script.LowDuck`, flag render.low_duck), step for step and number for number, so a clip
 * made on this device ducks the same kicks by the same amount as one made in the cloud.
 *
 * 1. Lined up or not: `onsetOffset` over the duck's window (at least 4 s of it, centred) on placed
 *    A and nudged B, reaching 45 ms each way as the audit's beat check does. Within 2 ms the duck plays; further apart, or with no clear answer, the low
 *    end changes hands outright on the duck's `swap` downbeat (8 ms declick), or with no `swap`
 *    the recipe's curves play as drawn.
 * 2. Snap each kick: a predicted hit (seconds of song B) goes through B's warp, moves by B's nudge,
 *    and snaps to the sample within 15 ms where B's low band (zero-phase lowpass at 200 Hz of B's
 *    nudged mono) rises most: the energy in the 5 ms after it less the 5 ms before it, from one
 *    float64 running sum. With no rise there the prediction stands.
 * 3. Draw the gain: each kick's dip is full `lead` early after a 3 ms attack, holds `hold`, comes
 *    back over `release`; overlapping kicks take the deeper dip. The depth eases in over `ramp`
 *    from `start` and out to `end`, at most 6 dB. A's low band is multiplied by
 *    `10 ** (-depthDb * window * dip / 20)`, exactly 1 outside the window.
 */

import { monoOf, onsetOffset } from './envelope';
import { type Channels, filtfilt, LOW_SPLIT_HZ, lowpassSection } from './filters';
import { f32, interp, roundHalfEven } from './npy';
import { type Curve, type LowDuck, SAMPLE_RATE, type Warp } from './script';

/** Seconds: beats this close after the nudge let both low ends sound together. */
export const ALIGNED = 0.002;
/** The shortest stretch the alignment is measured over, as the pocket nudge's. */
export const MEASURE_SECONDS = 4.0;
/** Seconds each way the alignment is searched over, as the audit's beat check reaches. */
export const MEASURE_REACH = 0.045;
/** Samples each side of a predicted kick searched for its rise: 15 ms. */
export const SNAP_REACH = 662;
/** Samples of low-band energy compared before and after a point: 5 ms. */
export const RISE_WINDOW = 220;
/** Seconds from no dip to the full dip, which is reached `lead` before the kick. */
export const ATTACK = 0.003;
/** Seconds the outright swap takes, ending `lead` before the downbeat, so it never clicks. */
export const SWAP_RAMP = 0.008;
/** `render.script.LOW_DUCK_MOST_DB`: past this a duck is heard as pumping. */
export const LOW_DUCK_MOST_DB = 6.0;

/** Do A's and B's onsets sit within `ALIGNED` of each other over the duck's window? */
export function aligned(duck: LowDuck, placedA: Channels, placedB: Channels): boolean {
  const count = placedA[0].length;
  const centre = (duck.start + duck.end) / 2;
  const half = Math.max((duck.end - duck.start) / 2, MEASURE_SECONDS / 2);
  const lo = Math.max(0, Math.trunc(Math.max(centre - half, 0) * SAMPLE_RATE));
  const hi = Math.min(count, Math.trunc((centre + half) * SAMPLE_RATE));
  if (hi <= lo) return false;
  const lag = onsetOffset(monoOf(placedA, lo, hi), monoOf(placedB, lo, hi), MEASURE_REACH);
  return lag !== null && Math.abs(lag) <= ALIGNED;
}

/** Each predicted kick (seconds of song B) as an output second of the clip: through B's warp,
 * then moved by B's nudge (`slide` reads B `nudge` seconds ahead). */
export function placedHits(duck: LowDuck, bWarp: Warp, nudge: number): number[] {
  return duck.hits.map((hit) => interp(hit, bWarp.source, bWarp.output) - nudge);
}

/** Each kick moved to where B's low band rises most within `SNAP_REACH` of it. */
export function snapped(duck: LowDuck, hits: number[], placedB: Channels): number[] {
  const count = placedB[0].length;
  const pad = SNAP_REACH + 2 * RISE_WINDOW;
  const first = Math.max(0, Math.trunc(duck.start * SAMPLE_RATE) - pad);
  const last = Math.min(count, Math.trunc(duck.end * SAMPLE_RATE) + pad);
  if (last - first <= 2 * RISE_WINDOW + 16) return [...hits];
  const mono = monoOf(placedB, first, last);
  const low = filtfilt(lowpassSection(LOW_SPLIT_HZ), mono, new Float32Array(mono.length));
  const size = low.length;
  // np.concatenate(([0.0], np.cumsum(low.astype(np.float64) ** 2))): a float32 squared is exact
  const energy = new Float64Array(size + 1);
  for (let index = 0; index < size; index += 1) energy[index + 1] = energy[index] + low[index] * low[index];
  return hits.map((hit) => {
    const centre = roundHalfEven(hit * SAMPLE_RATE) - first;
    const lo = Math.max(centre - SNAP_REACH, RISE_WINDOW);
    const hi = Math.min(centre + SNAP_REACH, size - RISE_WINDOW);
    if (hi < lo) return hit;
    let best = lo;
    let most = -Infinity;
    for (let at = lo; at <= hi; at += 1) {
      const rise = (energy[at + RISE_WINDOW] - energy[at]) - (energy[at] - energy[at - RISE_WINDOW]);
      if (rise > most) {
        most = rise;
        best = at;
      }
    }
    return most <= 0 ? hit : (first + best) / SAMPLE_RATE;
  });
}

/** A's low-band gain for samples `lo` to `hi` (float64): the dips under `hits` (output seconds),
 * scaled by the window's ease in and out. */
export function duckGain(duck: LowDuck, hits: number[], lo: number, hi: number): Float64Array {
  const length = Math.max(0, hi - lo);
  const span = duck.end - duck.start;
  const ramp = Math.min(duck.ramp, span / 2);
  const window = new Float64Array(length);
  for (let index = 0; index < length; index += 1) {
    const time = (lo + index) / SAMPLE_RATE;
    window[index] = ramp > 0
      ? Math.min(Math.max(Math.min((time - duck.start) / ramp, (duck.end - time) / ramp), 0), 1)
      : time >= duck.start && time <= duck.end ? 1 : 0;
  }
  const dip = new Float64Array(length);
  for (const hit of hits) {
    const down = hit - duck.lead;
    const riseFrom = down - ATTACK;
    const up = hit + duck.hold;
    const back = up + duck.release;
    const first = Math.max(lo, Math.floor(riseFrom * SAMPLE_RATE));
    const last = Math.min(hi, Math.ceil(back * SAMPLE_RATE) + 1);
    for (let sample = first; sample < last; sample += 1) {
      const x = sample / SAMPLE_RATE;
      let shape: number;
      if (x <= riseFrom) shape = 0;
      else if (x < down) shape = (x - riseFrom) / ATTACK;
      else if (x <= up) shape = 1;
      else if (x < back) shape = (back - x) / duck.release;
      else shape = 0;
      if (shape > dip[sample - lo]) dip[sample - lo] = shape;
    }
  }
  const depth = Math.min(Math.max(duck.depthDb, 0), LOW_DUCK_MOST_DB);
  const out = new Float64Array(length);
  for (let index = 0; index < length; index += 1) out[index] = 10 ** ((-depth * window[index] * dip[index]) / 20);
  return out;
}

/** The low end traded outright on `swap` (an output second) through the duck's window: A's band
 * at its level where the window opens until the swap, B's at its level where it closes from it. */
export function swapped(duck: LowDuck, swap: number, lowA: Float32Array, lowB: Float32Array, aCurve: Curve, bCurve: Curve): { a: Float32Array; b: Float32Array } {
  const count = lowA.length;
  const lo = Math.max(0, Math.ceil(duck.start * SAMPLE_RATE));
  const hi = Math.min(count, Math.floor(duck.end * SAMPLE_RATE) + 1);
  if (hi <= lo) return { a: lowA, b: lowB };
  const keepA = interp(duck.start, aCurve.times, aCurve.values);
  const keepB = interp(duck.end, bCurve.times, bCurve.values);
  const to = swap - duck.lead;
  const since = to - SWAP_RAMP;
  for (let sample = lo; sample < hi; sample += 1) {
    const time = sample / SAMPLE_RATE;
    const share = time <= since ? 1 : time < to ? (to - time) / SWAP_RAMP : 0;
    lowA[sample] = f32(keepA * share);
    lowB[sample] = f32(keepB * (1 - share));
  }
  return { a: lowA, b: lowB };
}

/** A's and B's low-band gains with the duck played (float32 per sample), or null for a side that
 * keeps its curve as drawn (`render.duck.low_ends`). `placedB` is B placed and nudged by `nudge`. */
export function lowEnds(duck: LowDuck, placedA: Channels, placedB: Channels, aCurve: Curve, bCurve: Curve, bWarp: Warp, nudge: number): { a: Float32Array | null; b: Float32Array | null } {
  const count = placedA[0].length;
  if (!aligned(duck, placedA, placedB)) {
    if (duck.swap === undefined || duck.swap === null) return { a: null, b: null };
    const swap = interp(duck.swap, bWarp.source, bWarp.output) - nudge;
    return swapped(duck, swap, aCurve.sample(count), bCurve.sample(count), aCurve, bCurve);
  }
  const hits = snapped(duck, placedHits(duck, bWarp, nudge), placedB);
  const lowA = aCurve.sample(count);
  const lo = Math.max(0, Math.trunc(duck.start * SAMPLE_RATE));
  const hi = Math.min(count, Math.trunc(duck.end * SAMPLE_RATE) + 1);
  if (hi > lo) {
    const gain = duckGain(duck, hits, lo, hi);
    for (let sample = lo; sample < hi; sample += 1) lowA[sample] = f32(lowA[sample] * gain[sample - lo]);
  }
  return { a: lowA, b: null };
}
