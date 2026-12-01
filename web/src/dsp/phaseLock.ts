/** Phase lock for a beatmatched seam (cloud.phase_lock).
 *
 * A seam's two beat grids come from estimates: a tempo from autocorrelation and a phase chosen
 * at 1/64-beat steps. Each can be off by a few milliseconds per beat, and over a 16-bar overlap
 * that adds up to a flam: two kicks heard apart. Listeners hear kicks 12 to 30 ms apart as a flam
 * and more as a trainwreck, so an overlap is kept within 10 ms where it can be and never past
 * 20 ms ("Smooth DJ mix transitions", rule 1; Kunchur 2023; Hirsh via Divenyi 2004).
 *
 * Before the seam plays, this measures where the two songs' kicks really fall against each other:
 * the low band (under 150 Hz) of A and of B as the schedule will play them, at the start and at the
 * end of the overlap, cross-correlated a millisecond at a time. The lag at the start is B's phase
 * error; the change from start to end is its tempo error. B's grid is moved and rescaled by both and
 * the seam is scripted again, so its entry and its stretch ratio come from what the audio says
 * (Ishizaki et al. 2009 align overlaps on beat power the same way). A seam that still misses 20 ms
 * after that, or one with no shared kick to measure, is left to moves that need no locked beat.
 *
 * Only the overlap's two edges are read, a few bars each, so it costs a few milliseconds.
 */

import { filtfilt, lowpassSection } from './render/filters';
import type { PcmLike } from './seamProvider';
import { scriptSeam, type ScriptRequest } from './seamScript';
import type { SeamSchedule, TrackTiming } from './seams';

/** What an overlap aims for, and the most it may miss by. */
export const PHASE_TARGET_MS = 10;
export const PHASE_LIMIT_MS = 20;
/** The kick's band. */
export const KICK_BAND_HZ = 150;
/** One envelope frame. */
const HOP_SECONDS = 0.001;
/** Lags searched each way. Past this the grids disagree by more than a phase error can explain. */
export const MAX_LAG_MS = 80;
/** A normalised correlation below this means no shared kick to lock on (a break, no drums). */
export const MIN_MATCH = 0.3;
/** Bars read at each edge of the overlap, at most. */
const WINDOW_BARS = 4;

export const PHASE_LOCK_IMPLEMENTATION = 'phase-lock-v1';

/** What was measured on a seam, kept on its record so ratings can be read against real timing. */
export interface PhaseNote {
  /** B's lag behind A at the start and end of the overlap, as first scripted (ms, + is B late). */
  beforeMs: [number, number];
  /** The same after the correction, when one was made. */
  afterMs?: [number, number];
  /** How strongly the two kicks matched, 0 to 1 (the weaker edge). */
  match: number;
  corrected: boolean;
  /** Why nothing was corrected, or why the seam left its beatmatch. */
  note?: string;
  implementation: string;
}

/** Onset strength of one song's low band, one value per output millisecond from `outputFrom`, for
 * audio read from `sourceFrom` at `rate` source seconds per output second. */
export function kickEnvelope(pcm: PcmLike, sourceFrom: number, rate: number, frames: number): Float32Array {
  const sampleRate = pcm.sampleRate;
  // one frame before the window too, so the first frame's rise is measured, not assumed
  const first = Math.max(0, Math.floor((sourceFrom - HOP_SECONDS * rate) * sampleRate) - 1);
  const span = Math.ceil((frames + 3) * HOP_SECONDS * rate * sampleRate) + 2;
  const total = Math.floor(pcm.duration * sampleRate);
  const last = Math.min(total, first + span);
  const out = new Float32Array(frames);
  if (last - first <= 16) return out;
  const mono = new Float32Array(last - first);
  const channels = Math.max(1, pcm.numberOfChannels);
  for (let channel = 0; channel < channels; channel += 1) {
    const data = pcm.getChannelData(channel);
    for (let index = 0; index < mono.length; index += 1) mono[index] += (data[first + index] ?? 0) / channels;
  }
  const low = filtfilt(lowpassSection(KICK_BAND_HZ, sampleRate), mono, new Float32Array(mono.length));
  // the energy of each output millisecond, compressed, then its rise: where a kick lands
  const levelAt = (frame: number) => {
    const from = Math.round((sourceFrom + frame * HOP_SECONDS * rate) * sampleRate) - first;
    const to = Math.round((sourceFrom + (frame + 1) * HOP_SECONDS * rate) * sampleRate) - first;
    let sum = 0;
    let count = 0;
    for (let index = Math.max(0, from); index < Math.min(low.length, Math.max(from + 1, to)); index += 1) {
      sum += low[index] * low[index];
      count += 1;
    }
    return Math.log1p(1000 * (count ? sum / count : 0));
  };
  let previous = levelAt(-1);
  for (let frame = 0; frame < frames; frame += 1) {
    const level = levelAt(frame);
    out[frame] = Math.max(0, level - previous);
    previous = level;
  }
  return out;
}

/** The lag of `b` behind `a` (frames, + is b later) that matches them best within `maxLag`, to a
 * fraction of a frame, and how well it matches (normalised correlation, 0 to 1). */
export function bestLag(a: Float32Array, b: Float32Array, maxLag: number): { lag: number; match: number } {
  let energyA = 0;
  let energyB = 0;
  for (let index = 0; index < a.length; index += 1) energyA += a[index] * a[index];
  for (let index = 0; index < b.length; index += 1) energyB += b[index] * b[index];
  const scale = Math.sqrt(energyA * energyB);
  if (!(scale > 0)) return { lag: 0, match: 0 };
  const scores = new Float64Array(2 * maxLag + 1);
  let best = 0;
  for (let lag = -maxLag; lag <= maxLag; lag += 1) {
    let sum = 0;
    const from = Math.max(0, -lag);
    const to = Math.min(a.length, b.length - lag);
    for (let index = from; index < to; index += 1) sum += a[index] * b[index + lag];
    scores[lag + maxLag] = sum / scale;
    if (scores[lag + maxLag] > scores[best]) best = lag + maxLag;
  }
  // a parabola through the peak and its neighbours places it between frames
  let offset = 0;
  if (best > 0 && best < scores.length - 1) {
    const [left, peak, right] = [scores[best - 1], scores[best], scores[best + 1]];
    const curve = left - 2 * peak + right;
    if (curve < 0) offset = Math.max(-0.5, Math.min(0.5, (0.5 * (left - right)) / curve));
  }
  return { lag: best - maxLag + offset, match: Math.max(0, scores[best]) };
}

/** Where B's kicks fall against A's at the start and the end of a beatmatched overlap, as the
 * schedule plays them. Null when the schedule is not a measurable beatmatch. */
export function measureSeam(schedule: SeamSchedule, from: PcmLike, to: PcmLike, beatSeconds: number): { startMs: number; endMs: number; match: number; spanSeconds: number; windowSeconds: number } | null {
  if (schedule.kind !== 'beatmatch' || !schedule.bars) return null;
  const startEvent = schedule.events.find((event) => event.deck === 'b' && event.kind === 'start');
  if (!startEvent || startEvent.sourceAt === undefined) return null;
  const start = schedule.startSeconds;
  const end = start + schedule.windowSeconds;
  const rate = schedule.stretch?.ratio ?? 1;
  const window = Math.min(WINDOW_BARS * 4 * beatSeconds, schedule.windowSeconds / 2);
  if (!(window > 4 * beatSeconds * 0.9)) return null;
  const frames = Math.round(window / HOP_SECONDS);
  const maxLag = Math.round(MAX_LAG_MS / 1000 / HOP_SECONDS);
  const edge = (outputFrom: number) => {
    const a = kickEnvelope(from, outputFrom, 1, frames);
    const b = kickEnvelope(to, startEvent.sourceAt! + (outputFrom - start) * rate, rate, frames);
    return bestLag(a, b, maxLag);
  };
  const first = edge(start);
  const last = edge(end - window);
  return {
    startMs: first.lag * HOP_SECONDS * 1000,
    endMs: last.lag * HOP_SECONDS * 1000,
    match: Math.min(first.match, last.match),
    spanSeconds: end - window - start,
    windowSeconds: window,
  };
}

/** B's timing moved by `shiftSeconds` (its own seconds) at `pivot` and its tempo scaled by
 * `tempoScale`, so the scripted seam lands where the audio says. */
export function correctedTiming(b: TrackTiming, pivot: number, shiftSeconds: number, tempoScale: number): TrackTiming {
  const spacing = 1 / tempoScale;
  return {
    ...b,
    beats: b.beats.map((beat) => pivot + shiftSeconds + (beat - pivot) * spacing),
    tempo: { ...b.tempo, bpm: b.tempo.bpm * tempoScale },
  };
}

const within = (measured: { startMs: number; endMs: number }, limit: number) =>
  Math.abs(measured.startMs) <= limit && Math.abs(measured.endMs) <= limit;

/** The seam with B locked onto A's kicks, its request as scripted, and what was measured. A seam
 * that is not a beatmatch, or that already comes rendered or with stems, is returned unchanged. */
export function lockPhase(request: ScriptRequest, schedule: SeamSchedule, from: PcmLike, to: PcmLike): { schedule: SeamSchedule; request: ScriptRequest } {
  if (schedule.kind !== 'beatmatch' || schedule.rendered || schedule.stems || !schedule.bars || !(request.a.tempo.bpm > 0)) {
    return { schedule, request };
  }
  const beat = 60 / request.a.tempo.bpm;
  const keep = (extra: Partial<SeamSchedule>) => (scheduled: SeamSchedule): SeamSchedule => ({
    ...scheduled,
    ...(schedule.why && !scheduled.why ? { why: schedule.why } : {}),
    ...(schedule.chosenBy && !scheduled.chosenBy ? { chosenBy: schedule.chosenBy } : {}),
    ...extra,
  });
  const before = measureSeam(schedule, from, to, beat);
  if (!before) return { schedule, request };
  const note = (fields: Omit<PhaseNote, 'implementation' | 'beforeMs' | 'match'>): PhaseNote => ({
    beforeMs: [round(before.startMs), round(before.endMs)], match: round(before.match, 2), implementation: PHASE_LOCK_IMPLEMENTATION, ...fields,
  });
  if (before.match < MIN_MATCH) {
    return { schedule: { ...schedule, phase: note({ corrected: false, note: 'no shared kick to measure at the overlap' }) }, request };
  }
  if (within(before, PHASE_TARGET_MS)) {
    return { schedule: { ...schedule, phase: note({ corrected: false }) }, request };
  }
  const startEvent = schedule.events.find((event) => event.deck === 'b' && event.kind === 'start')!;
  const rate = schedule.stretch?.ratio ?? 1;
  // each lag is the middle of its window: B later still by the end means it runs slow by that share
  // of the span between the two middles, and its lag on the overlap's first beat is the first
  // window's less half a window of that drift. B is that much further into its own audio there.
  const drift = before.spanSeconds > 0 ? (before.endMs - before.startMs) / 1000 / before.spanSeconds : 0;
  const shift = (before.startMs / 1000 - drift * (before.windowSeconds / 2)) * rate;
  const pivot = startEvent.sourceAt!;
  const b = correctedTiming(request.b, pivot, shift, 1 - drift);
  // the same move, exit and length as first scripted: only where B lands and how fast it runs move
  const corrected: ScriptRequest = {
    ...request,
    b,
    move: schedule.style ?? request.move,
    exitSeconds: schedule.startSeconds,
    entrySeconds: pivot + shift,
    bars: schedule.bars,
  };
  const again = scriptSeam(corrected);
  const after = again.kind === 'beatmatch' ? measureSeam(again, from, to, beat) : null;
  if (after && after.match >= MIN_MATCH && within(after, PHASE_LIMIT_MS)) {
    const afterMs: [number, number] = [round(after.startMs), round(after.endMs)];
    return { schedule: keep({ phase: note({ corrected: true, afterMs }) })(again), request: corrected };
  }
  // Before giving up on beatmatching altogether, try shortening a 16+ bar overlap to 8 bars:
  // halving the overlap halves accumulated drift and often locks cleanly within PHASE_LIMIT_MS.
  if (schedule.bars > 8) {
    const shorter: ScriptRequest = { ...corrected, bars: 8 };
    const shorterSchedule = scriptSeam(shorter);
    const shorterMeasure = shorterSchedule.kind === 'beatmatch' ? measureSeam(shorterSchedule, from, to, beat) : null;
    if (shorterMeasure && shorterMeasure.match >= MIN_MATCH && within(shorterMeasure, PHASE_LIMIT_MS)) {
      const afterMs: [number, number] = [round(shorterMeasure.startMs), round(shorterMeasure.endMs)];
      return {
        schedule: keep({ phase: note({ corrected: true, afterMs, note: 'shortened to 8 bars to lock kicks' }) })(shorterSchedule),
        request: shorter,
      };
    }
  }
  // the beats can't be held together: the moves that need no locked beat take over
  const reason = `the beats could not be locked within ${PHASE_LIMIT_MS} ms (${Math.round(Math.abs(before.startMs))} to ${Math.round(Math.abs(before.endMs))} ms apart)`;
  const loose: ScriptRequest = { ...request, move: 'auto', b: { ...request.b, tempo: { ...request.b.tempo, confidence: 0 } } };
  const instead = scriptSeam(loose);
  const degraded = [...(instead.degraded ?? []), { wanted: schedule.style ?? 'beatmatch', instead: instead.style ?? instead.kind, reason }];
  return {
    schedule: keep({ degraded, phase: note({ corrected: false, note: reason, ...(after ? { afterMs: [round(after.startMs), round(after.endMs)] as [number, number] } : {}) }) })(instead),
    request: loose,
  };
}

function round(value: number, places = 1): number {
  const scale = 10 ** places;
  return Math.round(value * scale) / scale;
}
