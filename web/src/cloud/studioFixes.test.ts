import { describe, expect, it, vi } from 'vitest';
import type { MadeSeam, NoSeam } from '../dsp/render/seamMaker';
import {
  RENDER_MAX_SECONDS_PER_CLIP_SECOND, RENDER_SPEED_MAX_AGE_MS, RENDER_SPEED_MIN_SAMPLES, RENDER_SPEED_PADDING, RenderSpeedGate, SLOW_RENDER_REASON,
} from '../dsp/render/speedGate';
import type { KeyValueStore } from '../dsp/stems/gate';
import { LEAVE_AFTER_SECONDS } from '../dsp/seams';
import type { CandidatesAnswer } from './deviceStudio';
import { forgetVerdicts, pairVerdicts, verdictsOf } from './pairVerdicts';
import { CLIP_MEMORY_BYTES, clipBytes, clipMemoryBudget, overBudget, PHONE_CLIP_MEMORY_BYTES, smallMemory, withoutAudio } from './studioBook';
import { leaveAfterFor, startsInside, topStart } from './studioLeave';
import { keepable, MAX_TRIES, mayRetry, nextFailure, RETRY_BACKOFF_MS, retryable } from './studioRetry';

// The device studio's pure parts from the engine audit's device fixes: retries (D2), the clip
// memory bound (D9), render speed (D10), the second ask that keeps a seam out of the one before
// (the browser half of C1) and the member's pair ratings (D13).

const none = (reason: string): NoSeam => ({ status: 'none', reason, attempts: [], tookMs: 0, implementation: 'x' });

function made(seconds: number, extra: Partial<MadeSeam> = {}): MadeSeam {
  const channels = [new Float32Array(seconds * 100), new Float32Array(seconds * 100)];
  return {
    status: 'clip', move: 'bass_swap_blend', option: 0, facts: { passed: true, failures: [] } as never, passed: true, nearMiss: false, fellBack: false,
    beatsAligned: true, attempts: [], tookMs: 1, implementation: 'x',
    rendered: { channels, sampleRate: 100, aStartSample: 0, bEndSample: 0, levels: { a: 1, b: 1 }, switchAt: 0, bWarp: { output: [0, 1], source: [0, 1] }, implementation: 'x' },
    ...extra,
  };
}

function memoryStore(): KeyValueStore & { items: Map<string, string> } {
  const items = new Map<string, string>();
  return { items, getItem: (key) => items.get(key) ?? null, setItem: (key, value) => void items.set(key, value), removeItem: (key) => void items.delete(key) };
}

describe('trying a failed seam again (D2)', () => {
  it('retries a missing clip, never one no longer wanted or abandoned, and never a made clip', () => {
    expect(retryable(none('the planner had no transition for these songs'), false)).toBe(true);
    expect(retryable(none('it was no longer wanted'), false)).toBe(false);
    expect(retryable(none('it ran out of time'), true)).toBe(false);
    expect(retryable(made(1, { passed: false }), false)).toBe(false);
    expect(retryable(null, false)).toBe(false);
  });

  it('keeps on the device only a clip that passed or was a near miss', () => {
    expect(keepable({ passed: true, nearMiss: false })).toBe(true);
    expect(keepable({ passed: false, nearMiss: true })).toBe(true);
    expect(keepable({ passed: false, nearMiss: false })).toBe(false);
  });

  it('backs off 15 s, then 1 min, then stops for the visit; a new planner answer starts again', () => {
    const first = nextFailure(undefined, 'f1', 1_000);
    expect(first).toEqual({ tries: 1, retryAt: 1_000 + RETRY_BACKOFF_MS[0], version: 'f1' });
    expect(mayRetry(first, 1_000 + RETRY_BACKOFF_MS[0] - 1)).toBe(false);
    expect(mayRetry(first, 1_000 + RETRY_BACKOFF_MS[0])).toBe(true);
    const second = nextFailure(first, 'f1', 20_000);
    expect(second.retryAt).toBe(20_000 + RETRY_BACKOFF_MS[1]);
    const third = nextFailure(second, 'f1', 90_000);
    expect(third).toMatchObject({ tries: MAX_TRIES, retryAt: null });
    expect(mayRetry(third, Number.MAX_SAFE_INTEGER)).toBe(false);
    // another fingerprint: the seam gets its tries again
    expect(nextFailure(third, 'f2', 100_000)).toEqual({ tries: 1, retryAt: 100_000 + RETRY_BACKOFF_MS[0], version: 'f2' });
    // no answer at all keeps counting, so a silent planner is asked at most MAX_TRIES times
    expect(nextFailure(nextFailure(nextFailure(undefined, '', 0), '', 1), '', 2).retryAt).toBeNull();
    expect(mayRetry(undefined, 0)).toBe(true);
  });
});

describe('the clip memory bound (D9)', () => {
  it('is smaller on a device with little memory, or one that does not say, by measurement only', () => {
    expect(smallMemory({ deviceMemory: 4 })).toBe(true);
    expect(smallMemory({ deviceMemory: 8, heapLimit: 512 * 1024 * 1024 })).toBe(false);
    expect(smallMemory({ heapLimit: 1024 * 1024 * 1024 })).toBe(true);
    expect(smallMemory({ heapLimit: 4 * 1024 * 1024 * 1024 })).toBe(false);
    expect(smallMemory({})).toBe(true);
    expect(clipMemoryBudget({ deviceMemory: 2 })).toBe(PHONE_CLIP_MEMORY_BYTES);
    expect(clipMemoryBudget({ deviceMemory: 16 })).toBe(CLIP_MEMORY_BYTES);
    expect(PHONE_CLIP_MEMORY_BYTES).toBeLessThan(CLIP_MEMORY_BYTES);
  });

  it('drops played clips first, oldest first, counts a shared clip once, and never the next seam', () => {
    const played = made(10);
    const older = made(10);
    const coming = made(10);
    const next = made(10);
    const size = clipBytes(played);
    expect(size).toBe(2 * 10 * 100 * 4);
    const holdings = [
      { id: 'next', made: next, rank: Infinity, age: 0 },
      { id: 'coming', made: coming, rank: 2, age: 1 },
      { id: 'played', made: played, rank: 0, age: 5 },
      { id: 'older', made: older, rank: 0, age: 2 },
      // the book and a seam in hand holding one clip: counted once
      { id: 'book-next', made: next, rank: 0, age: 0 },
    ];
    expect(overBudget(holdings, 4 * size)).toEqual([]);
    // one clip over: the oldest played one goes
    expect(overBudget(holdings, 3 * size)).toEqual(['book-next', 'older']);
    // far over: everything but the next seam's clip, which the book's copy shares
    expect(overBudget(holdings, 0)).toEqual(['book-next', 'older', 'played', 'coming']);
  });

  it('keeps a clip\'s story without its audio', () => {
    const one = made(3);
    const bare = withoutAudio(one);
    expect(bare.rendered.channels).toEqual([]);
    expect(clipBytes(bare)).toBe(0);
    expect(bare.move).toBe(one.move);
    expect(one.rendered.channels).toHaveLength(2);
  });
});

describe('render speed on this device (D10)', () => {
  it('knows nothing until it has rendered, then expects each take from its median, padded', () => {
    const store = memoryStore();
    const gate = new RenderSpeedGate('web-render-1+wsola-stretch-v1', store, () => 1_000);
    expect(gate.state()).toEqual({ supported: true, secondsPerClipSecond: null });
    expect(gate.expectedMs(30)).toBeNull();
    gate.record(30, 3_000);
    expect(gate.expectedMs(30)).toBeCloseTo(0.1 * 30 * 1000 * RENDER_SPEED_PADDING, 6);
    // kept on the device for the next visit, by renderer
    expect(new RenderSpeedGate('web-render-1+wsola-stretch-v1', store, () => 2_000).expectedMs(30)).not.toBeNull();
    expect(new RenderSpeedGate('another renderer', store, () => 2_000).expectedMs(30)).toBeNull();
  });

  it('stops promising clips only after enough slow takes, and forgets after 30 days', () => {
    const store = memoryStore();
    let now = 1_000;
    const gate = new RenderSpeedGate('r', store, () => now);
    const slow = (RENDER_MAX_SECONDS_PER_CLIP_SECOND + 0.1) * 30 * 1000;
    for (let take = 1; take < RENDER_SPEED_MIN_SAMPLES; take += 1) gate.record(30, slow);
    expect(gate.refusal()).toBeNull();
    gate.record(30, slow);
    expect(gate.refusal()).toBe(SLOW_RENDER_REASON);
    now += RENDER_SPEED_MAX_AGE_MS + 1;
    expect(gate.refusal()).toBeNull();
  });
});

describe('a second ask when the planner starts inside the seam before (C1, browser half)', () => {
  const cue = (seconds: number) => [10, seconds, 'phrase', 1, 0] as [number, number, string, number, number];
  const answer = (exit: number): CandidatesAnswer => ({ options: [{ index: 0, option: { move: 'bass_swap_blend', bars: 8, exit_cue: cue(exit), entry_cue: cue(4) } }] });

  it('reads the top choice\'s start from its exit cue without a script', () => {
    expect(topStart(answer(42))).toBe(42);
    expect(topStart({ options: [] })).toBeNull();
  });

  it('asks again only when the start is inside the seam before, never under the settle rule', () => {
    expect(startsInside(answer(42), 50)).toBe(true);
    expect(startsInside(answer(42), 42)).toBe(false);
    expect(startsInside(answer(60), 50)).toBe(false);
    expect(leaveAfterFor(50)).toBe(50);
    expect(leaveAfterFor(5)).toBe(LEAVE_AFTER_SECONDS);
  });
});

describe('the member\'s Good and Bad for a pair (D13)', () => {
  it('avoids a move rated Bad and never Good, and prefers a move rated Good', () => {
    expect(verdictsOf({ seams: [
      { move: 'echo_out', rating: 'bad' }, { move: 'echo_out', rating: 'bad' },
      { move: 'bass_swap_blend', rating: 'good' }, { move: 'filter_sweep', rating: 'bad' }, { move: 'filter_sweep', rating: 'good' },
      { move: 'cut_on_one', rating: null }, { move: null, rating: 'bad' },
    ] })).toEqual({ avoid_moves: ['echo_out'], preferred_moves: ['bass_swap_blend', 'filter_sweep'] });
    expect(verdictsOf(null)).toEqual({});
  });

  it('reads a pair once in a while, by song ids only, and never throws', async () => {
    forgetVerdicts();
    const request = vi.fn(async () => ({ seams: [{ move: 'echo_out', rating: 'bad' }] })) as never;
    expect(await pairVerdicts(request, 1, 2, 0)).toEqual({ avoid_moves: ['echo_out'] });
    expect(await pairVerdicts(request, 1, 2, 1_000)).toEqual({ avoid_moves: ['echo_out'] });
    expect((request as unknown as { mock: { calls: unknown[][] } }).mock.calls).toEqual([['/seams?a=1&b=2']]);
    const failing = vi.fn(async () => { throw new Error('offline'); }) as never;
    expect(await pairVerdicts(failing, 3, 4, 0)).toEqual({});
    forgetVerdicts();
  });
});
