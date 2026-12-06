/** The numbers the audit measures on a seam that no check judges yet: audit/checks.py
 * `kick_lag_ms` and `switch_step_lu` (T-20261201-4fff). Kept on the seam's record, as the Desktop
 * keeps them, so ratings can be read against them before either is made a gate. */

import { integratedLoudness } from '../loudness';
import type { Rendered } from './engine';
import { monoOf } from './envelope';
import { type Channels, zeroPhaseLowpass } from './filters';
import { pyRound } from './npy';
import { SAMPLE_RATE } from './script';

export const KICK_BAND_HZ = 150.0;
export const KICK_HOP_SECONDS = 0.001;
export const KICK_MAX_LAG_MS = 80;
export const KICK_MIN_MATCH = 0.3;
export const SWITCH_WINDOW_SECONDS = 3.0;

const slice = (audio: Channels, from: number, to: number): Channels => audio.map((channel) => channel.subarray(from, to));

/** `_kick_envelope`: the rise of a song's low band, one value per millisecond. */
export function kickEnvelope(audio: Channels): Float64Array {
  const low = monoOf(zeroPhaseLowpass(audio, KICK_BAND_HZ));
  const hop = Math.trunc(KICK_HOP_SECONDS * SAMPLE_RATE);
  const usable = low.length - (low.length % hop);
  if (usable < 2 * hop) return new Float64Array(0);
  const frames = usable / hop;
  const level = new Float64Array(frames);
  for (let frame = 0; frame < frames; frame += 1) {
    let total = 0;
    for (let index = frame * hop; index < (frame + 1) * hop; index += 1) total += low[index] * low[index];
    level[frame] = Math.log1p((1000.0 * total) / hop);
  }
  const out = new Float64Array(frames);
  for (let frame = 1; frame < frames; frame += 1) out[frame] = Math.max(level[frame] - level[frame - 1], 0);
  return out;
}

/** `kick_lag_ms`: how far B's kicks land behind A's through the overlap (+ is B late), or null
 * where there is no shared kick to measure. */
export function kickLagMs(rendered: Rendered): number | null {
  const [start, end] = rendered.script.overlap;
  if (end - start < 2.0) return null;
  const lo = Math.trunc(start * SAMPLE_RATE);
  const hi = Math.trunc(end * SAMPLE_RATE);
  const envA = kickEnvelope(slice(rendered.aDry, lo, hi));
  const envB = kickEnvelope(slice(rendered.bDry, lo, hi));
  const size = Math.min(envA.length, envB.length);
  const reach = Math.trunc(KICK_MAX_LAG_MS / 1000 / KICK_HOP_SECONDS);
  if (size <= 2 * reach) return null;
  let aa = 0;
  let bb = 0;
  for (let index = 0; index < size; index += 1) {
    aa += envA[index] * envA[index];
    bb += envB[index] * envB[index];
  }
  const scale = Math.sqrt(aa * bb);
  if (!(scale > 0)) return null;
  const scores = new Float64Array(2 * reach + 1);
  for (let lag = -reach; lag <= reach; lag += 1) {
    const early = Math.max(0, -lag);
    const late = Math.max(0, lag);
    let total = 0;
    for (let index = 0; index < size - late - early; index += 1) total += envA[early + index] * envB[late + index];
    scores[lag + reach] = total / scale;
  }
  let best = 0;
  for (let index = 1; index < scores.length; index += 1) if (scores[index] > scores[best]) best = index;
  if (scores[best] < KICK_MIN_MATCH) return null;
  let offset = 0;
  if (best > 0 && best < scores.length - 1) {
    const [left, peak, right] = [scores[best - 1], scores[best], scores[best + 1]];
    const curve = left - 2 * peak + right;
    if (curve < 0) offset = Math.min(Math.max((0.5 * (left - right)) / curve, -0.5), 0.5);
  }
  return pyRound((best - reach + offset) * KICK_HOP_SECONDS * 1000.0, 1);
}

/** `switch_step_lu`: how much louder the mix is just after the overlap ends than just before it,
 * in LU, on `SWITCH_WINDOW_SECONDS` either side; null where either window runs off the clip. */
export function switchStepLu(rendered: Rendered): number | null {
  const window = Math.trunc(SWITCH_WINDOW_SECONDS * SAMPLE_RATE);
  const at = Math.trunc(rendered.script.overlap[1] * SAMPLE_RATE);
  const audio = rendered.audio;
  if (at - window < 0 || at + window > audio[0].length) return null;
  const before = integratedLoudness(slice(audio, at - window, at), SAMPLE_RATE);
  const after = integratedLoudness(slice(audio, at, at + window), SAMPLE_RATE);
  if (!(Number.isFinite(before) && Number.isFinite(after))) return null;
  return pyRound(after - before, 2);
}

/** `AuditReport.measures`: what the Desktop keeps on every seam record, under its names. */
export function seamMeasures(rendered: Rendered): Record<string, number> {
  const measures: Record<string, number> = {};
  if (rendered.script.expectsBeatsAligned) {
    const lag = kickLagMs(rendered);
    if (lag !== null) measures['kick lag ms'] = lag;
  }
  const step = switchStepLu(rendered);
  if (step !== null) measures['switch step lu'] = step;
  return measures;
}
