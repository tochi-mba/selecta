import { describe, expect, it } from 'vitest';
import { bestLag, kickEnvelope, lockPhase, measureSeam, MIN_MATCH, PHASE_LIMIT_MS, PHASE_TARGET_MS } from './phaseLock';
import type { PcmLike } from './seamProvider';
import { barsThatFit, foldTimings, scriptSeam, type ScriptRequest, type SeamAbilities } from './seamScript';
import type { TrackTiming } from './seams';

const RATE = 22050;

/** A song of low kicks (a 60 Hz thump) at `bpm`, the first at `phase` seconds. */
function kicks(bpm: number, seconds: number, phase: number, { thump = 60, level = 0.8 } = {}): PcmLike {
  const pcm = new Float32Array(Math.round(seconds * RATE));
  const period = 60 / bpm;
  for (let at = phase; at < seconds; at += period) {
    const start = Math.round(at * RATE);
    for (let index = 0; index < 0.15 * RATE && start + index < pcm.length; index += 1) {
      const t = index / RATE;
      pcm[start + index] += level * Math.sin(2 * Math.PI * thump * t) * Math.exp(-t / 0.05);
    }
  }
  return { sampleRate: RATE, duration: seconds, numberOfChannels: 1, getChannelData: () => pcm };
}

const grid = (bpm: number, through: number, atIndex: number, count = 400): number[] =>
  Array.from({ length: count }, (_, index) => through + (index - atIndex) * (60 / bpm)).filter((beat) => beat >= 0);

const timing = (bpm: number, beats: number[], seconds = 90): TrackTiming => ({ beats, tempo: { bpm, confidence: 0.9, ambiguous: false }, durationSeconds: seconds });

const ABLE: SeamAbilities = {
  beatmatch: { ok: true }, eqFilters: { ok: true }, stretch: { ok: true }, stems: { ok: false, reason: 'not here' }, echo: { ok: true },
};

function blend(a: TrackTiming, b: TrackTiming): ScriptRequest {
  return { a, b, move: 'blend', bars: 8, exitSeconds: 40.25, entrySeconds: 10, abilities: ABLE, phaseLimitMs: PHASE_LIMIT_MS, foldTempo: true };
}

describe('measuring two songs\' kicks against each other', () => {
  it('finds a lag a few milliseconds either way, to under a millisecond', () => {
    const a = kicks(120, 20, 1.0);
    for (const offset of [0.007, -0.025]) {
      const b = kicks(120, 20, 1.0 + offset);
      const frames = 8000;
      const found = bestLag(kickEnvelope(a, 2, 1, frames), kickEnvelope(b, 2, 1, frames), 80);
      expect(found.lag).toBeCloseTo(offset * 1000, 0);
      expect(found.match).toBeGreaterThan(MIN_MATCH);
    }
  });

  it('finds no shared kick in a song with none', () => {
    const silent: PcmLike = { sampleRate: RATE, duration: 20, numberOfChannels: 1, getChannelData: () => new Float32Array(20 * RATE) };
    const found = bestLag(kickEnvelope(kicks(120, 20, 1), 2, 1, 8000), kickEnvelope(silent, 2, 1, 8000), 80);
    expect(found.match).toBeLessThan(MIN_MATCH);
  });
});

describe('locking a seam onto the kicks (cloud.phase_lock)', () => {
  // A: 120 BPM, measured exactly. B really is 120 BPM with its kick 7 ms after its grid line, but
  // its estimate says 120.36 BPM (0.3 percent fast): played as estimated, it lands late and drifts
  const a = timing(120, grid(120, 0.25, 0));
  const bAudio = kicks(120, 90, 0.007);
  const b = timing(120.36, grid(120.36, 10, 20));
  const aAudio = kicks(120, 90, 0.25);

  it('measures the seam as scripted from the estimates: late from the start and later by the end', () => {
    const schedule = scriptSeam(blend(a, b));
    expect(schedule.kind).toBe('beatmatch');
    const measured = measureSeam(schedule, aAudio, bAudio, 0.5)!;
    expect(measured.startMs).toBeGreaterThan(5);
    expect(measured.endMs - measured.startMs).toBeGreaterThan(10);
  });

  it('moves and rescales B so the kicks land together, keeping the move, exit and length', () => {
    const request = blend(a, b);
    const first = scriptSeam(request);
    const { schedule } = lockPhase(request, first, aAudio, bAudio);
    expect(schedule.phase?.corrected).toBe(true);
    const [startMs, endMs] = schedule.phase!.afterMs!;
    expect(Math.abs(startMs)).toBeLessThanOrEqual(PHASE_TARGET_MS);
    expect(Math.abs(endMs)).toBeLessThanOrEqual(PHASE_TARGET_MS);
    expect(schedule.style).toBe(first.style);
    expect(schedule.startSeconds).toBe(first.startSeconds);
    expect(schedule.bars).toBe(first.bars);
  });

  it('leaves a seam whose kicks already land together alone', () => {
    const exact = timing(120, grid(120, 10.007, 20));
    const request = blend(a, exact);
    const first = scriptSeam(request);
    const { schedule } = lockPhase(request, first, aAudio, bAudio);
    expect(schedule.phase?.corrected).toBe(false);
    expect(schedule.events).toEqual(first.events);
  });

  it('changes nothing when there is no kick to measure, and says so', () => {
    const quiet: PcmLike = { sampleRate: RATE, duration: 90, numberOfChannels: 1, getChannelData: () => new Float32Array(90 * RATE) };
    const request = blend(a, b);
    const first = scriptSeam(request);
    const { schedule } = lockPhase(request, first, aAudio, quiet);
    expect(schedule.events).toEqual(first.events);
    expect(schedule.phase?.note).toMatch(/no shared kick/);
  });

  it('leaves a seam that is not a beatmatch untouched', () => {
    const request: ScriptRequest = { ...blend(a, b), move: 'cut_on_one' };
    const first = scriptSeam(request);
    expect(lockPhase(request, first, aAudio, bAudio).schedule).toBe(first);
  });
});

describe('drift and tempo octaves in the script', () => {
  it('holds an unstretched overlap to 20 ms of drift, not an eighth of a beat', () => {
    // 1 percent apart at 120 BPM: an eighth of a beat allowed 2 bars, 20 ms allows 1
    expect(barsThatFit(8, 0.5, 0.01)).toBe(2);
    expect(barsThatFit(8, 0.5, 0.01, 32, PHASE_LIMIT_MS)).toBe(1);
    // 0.04 percent apart drifts about 13 ms over 16 bars: still a full blend
    expect(barsThatFit(16, 0.5, 0.0004, 32, PHASE_LIMIT_MS)).toBe(16);
  });

  it('plays songs an octave apart on one pulse, and only within 3 percent', () => {
    const slow = timing(70, grid(70, 0, 0));
    const fast = timing(141, grid(141, 0, 0));
    const folded = foldTimings(slow, fast);
    expect(folded.folded).toBe('b');
    expect(folded.b.tempo.bpm).toBeCloseTo(70.5, 5);
    expect(folded.b.beats[1]).toBeCloseTo(2 * (60 / 141), 6);
    expect(foldTimings(slow, timing(150, grid(150, 0, 0))).folded).toBeNull();
    expect(foldTimings(timing(100, []), timing(141, [])).folded).toBeNull();
  });

  it('does not refuse a song whose octave is in doubt when the other is at its very tempo', () => {
    const doubtful: TrackTiming = { ...timing(124, grid(124, 0, 0)), tempo: { bpm: 124, confidence: 0.9, ambiguous: true } };
    const { a: sureNow } = foldTimings(doubtful, timing(125, grid(125, 0, 0)));
    expect(sureNow.tempo.ambiguous).toBe(false);
    const schedule = scriptSeam({ ...blend(timing(124, grid(124, 0.25, 0)), doubtful), foldTempo: true });
    expect(schedule.kind).toBe('beatmatch');
  });
});
