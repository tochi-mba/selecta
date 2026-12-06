/** Where a clip's limiter may act: src/selecta/render/limit_span.py, line for line.
 *
 * Songs play at a gain that holds their loudest sample at -1 dBFS, while the clip limiter holds
 * true peaks to -1.1 dBTP, so limiting a whole clip turned down the native song's peaks at each end
 * and the level stepped at the joins (audit C12). The limiter now acts only where the clip is more
 * than one song as it plays alone, with its gain exactly 1 at the clip's edges (peakLimit.ts
 * `limit`'s span and edge): where two layers sound at once, where a part is changed (a fader, EQ
 * or band curve away from 1, a filter, a key move, a duck, an extra layer, a vinyl brake), and
 * where an echo or wash is sent, until its tail has died. Read from the script alone, so both
 * engines find the same samples. The audit's true peak reads the same stretch less the eased
 * edges (`governed`).
 */

import type { Channels } from './filters';
import { limitMeasured, peaksDb, truePeaks } from './peakLimit';
import { type Curve, heardWarp, type Part, SAMPLE_RATE, samplesOf, type TransitionScript } from './script';

/** Seconds added at each end of the stretch for filter ringing and the pocket nudge. */
export const PAD = 0.05;
/** The player's join at each end of a clip: the limiter's gain is exactly 1 over it. */
export const JOIN_SECONDS = 0.03;
/** peakLimit's release: its look-ahead, and its ease back to 1 near the edges. */
export const RELEASE_MS = 80;
const FLAT = 1e-9;
/** effects.ts echoTail makes repeats while their level is above this. */
const ECHO_QUIET = 0.01;
/** The room's pre-delay; its tail then lasts 1.5 times the decay. */
const ROOM_PREDELAY = 0.015;

type Stretch = [number, number];

/** The stretch of [first, last] where `curve` is away from `value` (held flat beyond its ends). */
function deviates(curve: Curve, value: number, first: number, last: number): Stretch | null {
  const { times, values } = curve;
  const away = Array.from(values, (entry) => Math.abs(entry - value) > FLAT);
  const firstAway = away.indexOf(true);
  if (firstAway < 0) return null;
  const lastAway = away.lastIndexOf(true);
  let start = firstAway === 0 ? first : times[firstAway - 1];
  let end = lastAway === away.length - 1 ? last : times[lastAway + 1];
  start = Math.max(start, first);
  end = Math.min(end, last);
  return end > start ? [start, end] : null;
}

/** How long the echo rings past its send: the repeats above 1% times the delay, which is the tail
 * itself (`echo_tail` stops at the same 1%); measured, the span ends the pad past the tail's last
 * sound (limitSpan.test.ts, tests/test_limit_span_tails.py; T-20261204-2b28). */
function echoSeconds(part: Part): number {
  if (!part.echo) return 0;
  let repeats = 0;
  let gain = part.echo.wet;
  while (gain > ECHO_QUIET && repeats < 10_000) {
    repeats += 1;
    gain *= part.echo.feedback;
  }
  return repeats * part.echo.delaySeconds;
}

function washSeconds(part: Part): number {
  return part.wash ? part.wash.decaySeconds * 1.5 + ROOM_PREDELAY : 0;
}

function heard(part: Part): Stretch {
  const warp = heardWarp(part);
  return [warp.output[0], warp.output[warp.output.length - 1]];
}

/** Where `part` is not the song as it plays alone. */
function changed(part: Part, duration: number): Stretch[] {
  const [first, last] = heard(part);
  const found: Stretch[] = [];
  for (const curve of [part.gain, part.low, part.mid, part.high]) {
    const stretch = deviates(curve, 1, first, last);
    if (stretch) found.push(stretch);
  }
  if (part.highpass || part.lowpass) found.push([first, last]);
  if (part.keyMove) found.push([first, Math.min(last, part.keyMove.back)]);
  if (part.lowDuck) found.push([part.lowDuck.start, part.lowDuck.end]);
  const sends: [unknown, Curve | null, number][] = [
    [part.echo, part.echoSend, echoSeconds(part)],
    [part.wash, part.washSend, washSeconds(part)],
  ];
  for (const [effect, send, ring] of sends) {
    if (!effect || !send) continue;
    const stretch = deviates(send, 0, first, last);
    if (stretch) found.push([stretch[0], Math.min(duration, stretch[1] + ring)]);
  }
  return found;
}

/** `span`: output seconds the limiter may act on, or null where the clip is only ever one song as
 * it plays alone. */
export function limitSpan(script: TransitionScript): Stretch | null {
  const duration = script.duration;
  const parts = [script.a, script.b, ...script.extras];
  const ranges = parts.map(heard);
  let found: Stretch[] = [];
  const [start, end] = script.overlap;
  if (end > start) found.push([start, end]);
  ranges.forEach(([firstI, lastI], index) => {
    for (const [firstJ, lastJ] of ranges.slice(index + 1)) {
      if (Math.min(lastI, lastJ) > Math.max(firstI, firstJ)) found.push([Math.max(firstI, firstJ), Math.min(lastI, lastJ)]);
    }
  });
  for (const part of parts) found.push(...changed(part, duration));
  // an extra layer (a stem lane, a voice) is never the song as it plays alone
  found.push(...ranges.slice(2));
  const brake = script.meta.vinyl_brake;
  if (Array.isArray(brake) && brake.length === 2) found.push([Number(brake[0]), Number(brake[1])]);
  found = found.filter(([from, to]) => to > from);
  if (!found.length) return null;
  const lo = Math.max(0, Math.min(...found.map(([from]) => from)) - PAD);
  const hi = Math.min(duration, Math.max(...found.map(([, to]) => to)) + PAD);
  return hi > lo ? [lo, hi] : null;
}

/** `samples`: the span as samples of a clip `count` long, [first, one past the last); [0, 0] for none. */
export function limitSamples(script: TransitionScript, count: number): [number, number] {
  const found = limitSpan(script);
  if (!found) return [0, 0];
  const lo = Math.min(count, Math.max(0, samplesOf(found[0])));
  const hi = Math.min(count, Math.max(lo, samplesOf(found[1])));
  return [lo, hi];
}

/** The player's join in samples (engine.ts SEAM_SECONDS). */
export const joinSamples = (): number => Math.trunc(JOIN_SECONDS * SAMPLE_RATE);

/** peakLimit's window: odd, at least 3. */
export const holdSamples = (releaseMs = RELEASE_MS): number => Math.max(3, Math.trunc((releaseMs / 1000) * SAMPLE_RATE)) | 1;

/** `limit`: the clip limited only where it mixes, its ends left exactly as they are, and the true
 * peak envelope the limiter measured (exact over the span, 0 elsewhere; peakLimit.ts
 * `limitMeasured`). */
export function limitMixed(script: TransitionScript, mixed: Channels): { audio: Channels; peaks: Float32Array } {
  return limitMeasured(mixed, -1.1, RELEASE_MS, { span: limitSamples(script, mixed[0].length), edge: joinSamples() });
}

/** `governed`: the samples where the limiter holds every peak to its ceiling, the span less the
 * edges where its gain eases back to exactly 1; [0, 0] for none. */
export function governed(script: TransitionScript, count: number): [number, number] {
  const [lo, hi] = limitSamples(script, count);
  const edge = joinSamples() + holdSamples();
  const first = Math.max(lo, edge);
  const last = Math.min(hi, count - edge);
  return last > first ? [first, last] : [0, 0];
}

/** The true peak in dBTP of a clip's envelope (`truePeaks` of it, exact at least over the span)
 * where its limiter governs. */
export function governedPeakDb(script: TransitionScript, peaks: Float32Array): number {
  const [first, last] = governed(script, peaks.length);
  return peaksDb(last > first ? peaks.subarray(first, last) : new Float32Array(0));
}

/** `mixed_true_peak_db`: the clip's true peak where its limiter governs. Each end of a clip is a
 * song as it plays alone, whose own peaks the player plays anyway. */
export function mixedTruePeakDb(script: TransitionScript, audio: Channels): number {
  const [first, last] = governed(script, audio[0].length);
  return governedPeakDb(script, last > first ? truePeaks(audio, first, last) : new Float32Array(audio[0].length));
}
