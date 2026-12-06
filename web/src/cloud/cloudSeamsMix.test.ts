import { afterEach, describe, expect, it } from 'vitest';
import { setFlags } from '../flags';
import type { Request } from './accountFacts';
import { cloudExportParts } from './cloudExport';
import {
  askPair, CloudSeams, earlierMoves, mixSoFar, pairKey, RECENT_MOVES, settledOf, STRAIGHT, type CloudPair, type SeamAnswer, type SettledSeam,
} from './cloudSeams';
import { seamWords } from './hosted/hostedWords';

// The context a cloud hand-off is asked with, as a hosted mix asks (src/selecta/hosted_mix_seams.py
// and hosted_context.py). A clip that starts inside the seam before is asked for again from that
// seam's end (C1). With planner.mix_variety each hand-off waits for the ones before it and names the
// mix so far: only clips count, each with its techniques and its second of the mix (C3). Playback
// and the export build it the same way, so both ask for the same seams.

const CLIP_SHA = 'c'.repeat(64);
const FILE_SHA = { a: 'a'.repeat(64), b: 'b'.repeat(64) };
const RATE = 44_100;
const ON = { 'cloud.local_export': true, 'cloud.device_render': true, 'cloud.brain': true, 'cloud.device_analysis': true, 'cloud.hosted_render': true, 'cloud.studio_seams': true };

const files = { a: { url: 'https://r2.test/a.flac?sig=1', sha256: FILE_SHA.a, sample_rate: RATE, seconds: 100 }, b: { url: 'https://r2.test/b.flac?sig=1', sha256: FILE_SHA.b, sample_rate: RATE, seconds: 100 } };
const levels = { a_gain_db: -2, b_gain_db: -3 };
const queued = (): SeamAnswer => ({ state: 'queued', files, levels });
function ready(start: number, end: number, extra: { move?: string; techniques?: string[] } = {}): SeamAnswer {
  return {
    state: 'ready', move: extra.move ?? 'bass_swap_blend', passed: true, fell_back: false, files, levels,
    clip: { url: 'https://r2.test/clip.flac?sig=1', sha256: CLIP_SHA, a_source_start: start, b_source_end: end, seconds: 6, sample_rate: RATE, switch_at: 3, b_warp: null, ...(extra.techniques ? { techniques: extra.techniques } : {}) },
  };
}

type Body = Record<string, unknown> & { a: number; b: number };

/** The seams route, answering each ask by its body; the signed links' bytes with their hashes. */
function route(answer: (body: Body, count: number) => SeamAnswer) {
  const bodies: Body[] = [];
  const request = (async (path: string, init?: RequestInit) => {
    expect(path).toBe('/hosted/seams');
    const body = JSON.parse(String(init?.body)) as Body;
    bodies.push(body);
    return answer(body, bodies.filter((one) => one.a === body.a && one.b === body.b).length);
  }) as Request;
  const hashes = new WeakMap<ArrayBuffer, string>();
  const fetchBytes = async (url: string) => {
    const bytes = new ArrayBuffer(8);
    hashes.set(bytes, url.includes('clip') ? CLIP_SHA : url.includes('/a.') ? FILE_SHA.a : FILE_SHA.b);
    return bytes;
  };
  return { bodies, request, fetchBytes, sha256: async (bytes: ArrayBuffer) => hashes.get(bytes) ?? '' };
}

const clipAudio = { duration: 6, length: 6 * RATE, sampleRate: RATE, numberOfChannels: 2, getChannelData: () => new Float32Array(6 * RATE) };
const pair = (a: number, b: number, move: string | null, at?: number): CloudPair => (at === undefined ? { a, b, move } : { a, b, move, at });
const without = (body: Body, key: string) => Object.fromEntries(Object.entries(body).filter(([name]) => name !== key));

afterEach(() => setFlags(null));

describe('what an answer counts for in the mix so far', () => {
  it('counts a clip by its move, techniques and end, a seam that plays straight as nothing, and the rest as not in yet', () => {
    const auto = pair(1, 2, null);
    expect(settledOf(ready(20, 4), auto)).toEqual({ move: 'bass_swap_blend', techniques: ['bass_swap_blend'], end: 4 });
    expect(settledOf(ready(20, 4, { techniques: ['bass_swap', 'eq_blend'] }), auto)?.techniques).toEqual(['bass_swap', 'eq_blend']);
    expect(settledOf({ ...ready(20, 4), move: null }, pair(1, 2, 'echo_out'))?.move).toBe('echo_out');
    expect(settledOf({ state: 'failed', why: 'no beat' }, auto)).toBe(STRAIGHT);
    expect(settledOf({ state: 'refused', why: 'busy' }, auto)).toBe(STRAIGHT);
    expect(settledOf(queued(), auto)).toBeNull();
    expect(settledOf({ state: 'waiting_for_analysis' }, auto)).toBeNull();
    expect(settledOf(null, auto)).toBeNull();
  });

  it('names only the clips before a hand-off, with their techniques and whole seconds, as a hosted mix does', () => {
    const pairs = [pair(1, 2, null, 100.5), null, pair(3, 4, 'echo_out', 302.5), pair(4, 5, null, 400.4)];
    const settled: (SettledSeam | null | undefined)[] = [{ move: 'bass_swap_blend', techniques: ['bass_swap', 'eq_blend'], end: 12 }, undefined, { move: 'echo_out', techniques: ['echo_out'], end: 8 }];
    expect(mixSoFar(3, pairs, settled)).toEqual({
      used_moves: { bass_swap_blend: 1, echo_out: 1 },
      recent_moves: ['bass_swap_blend', 'echo_out'],
      // Python's round: half to even
      played: [{ move: 'bass_swap_blend', techniques: ['bass_swap', 'eq_blend'], at: 100 }, { move: 'echo_out', techniques: ['echo_out'], at: 302 }],
      at: 400,
    });
    // a named move hears no earlier moves, only the mix so far
    expect(mixSoFar(2, pairs, settled)).toEqual({ played: [{ move: 'bass_swap_blend', techniques: ['bass_swap', 'eq_blend'], at: 100 }], at: 302 });
    // a seam that played straight counts nothing; nothing before: no context at all
    expect(mixSoFar(3, pairs, [STRAIGHT, undefined, null])).toBeUndefined();
    expect(mixSoFar(0, pairs, settled)).toBeUndefined();
  });

  it('keeps the ledger’s window of moves and transitions, and every count', () => {
    const count = RECENT_MOVES + 2;
    const pairs = Array.from({ length: count + 1 }, (_, index) => pair(index + 1, index + 2, null, index * 60));
    const settled = pairs.map((_, index) => ({ move: index % 2 ? 'echo_out' : 'bass_swap_blend', techniques: ['x'], end: 1 }));
    const context = mixSoFar(count, pairs, settled)!;
    expect(context.recent_moves).toHaveLength(RECENT_MOVES);
    expect(context.played).toHaveLength(RECENT_MOVES);
    expect(context.played![0].at).toBe(2 * 60);
    expect(Object.values(context.used_moves!).reduce((sum, n) => sum + n, 0)).toBe(count);
  });

  it('without planner.mix_variety, names the earlier moves chosen or planned for an automatic hand-off, as before', () => {
    const pairs = [pair(1, 2, 'echo_out'), pair(2, 3, null), null, pair(4, 5, null)];
    expect(earlierMoves(3, pairs, (at) => (at === 1 ? 'bass_swap_blend' : undefined))).toEqual({ used_moves: { echo_out: 1, bass_swap_blend: 1 }, recent_moves: ['echo_out', 'bass_swap_blend'] });
    expect(earlierMoves(0, pairs, () => undefined)).toBeUndefined();
    expect(earlierMoves(1, [pair(1, 2, null), pair(2, 3, 'echo_out')], () => 'bass_swap_blend')).toBeUndefined();
  });
});

describe('a clip that starts inside the seam before (C1)', () => {
  it('is asked for again at once from that seam’s end, and only then', async () => {
    const inside = route((body) => (body.leave_after === undefined ? ready(20, 4) : ready(31, 4)));
    const heard: unknown[] = [];
    const asked = await askPair(pair(2, 3, null), 'interactive', { ...inside, sleep: async () => undefined }, new AbortController().signal, undefined, undefined, { end: async () => 30, asked: (variety) => heard.push(variety) });
    expect(inside.bodies).toEqual([{ a: 2, b: 3, move: null, lane: 'interactive' }, { a: 2, b: 3, move: null, lane: 'interactive', leave_after: 30 }]);
    expect('ready' in asked && asked.ready.clip.a_source_start).toBe(31);
    expect(heard).toEqual([{ leave_after: 30 }]);
    // it starts as the seam before ends, or there is none: one ask
    for (const end of [20, null]) {
      const after = route(() => ready(20, 4));
      await askPair(pair(2, 3, null), 'interactive', { ...after, sleep: async () => undefined }, new AbortController().signal, undefined, undefined, { end: async () => end });
      expect(after.bodies).toHaveLength(1);
    }
  });
});

/** Seam 1 into 2 answers queued, then a clip whose B takes over at 12 s; seam 2 into 3 starts at
 * 10 s, inside it, until asked from 12 s. */
const twoSeams = (body: Body, count: number): SeamAnswer => {
  if (body.a === 1) return count === 1 ? queued() : ready(80, 12, { techniques: ['bass_swap', 'eq_blend'] });
  return body.leave_after === undefined ? ready(10, 4, { move: 'echo_out' }) : ready(14, 4, { move: 'echo_out' });
};
const ASKED_SECOND = { a: 2, b: 3, move: null, used_moves: { bass_swap_blend: 1 }, recent_moves: ['bass_swap_blend'], played: [{ move: 'bass_swap_blend', techniques: ['bass_swap', 'eq_blend'], at: 100 }], at: 220 };

describe('the cloud studio’s next two seams with the mix so far (planner.mix_variety)', () => {
  it('asks for a hand-off once the one before it is in, with the mix so far, and from its end when it starts inside', async () => {
    setFlags({ ...ON, 'planner.mix_variety': true });
    const wakes: (() => void)[] = [];
    const account = route(twoSeams);
    const cloud = new CloudSeams({ ...account, sleep: () => new Promise<void>((done) => wakes.push(done)), on: () => true, decode: async () => clipAudio });
    cloud.follow([pair(1, 2, null, 100), pair(2, 3, null, 220)], 0);
    await expect.poll(() => wakes.length).toBe(1);
    // the second waits its turn while the first is still being made
    expect(account.bodies).toEqual([{ a: 1, b: 2, move: null, lane: 'interactive' }]);
    wakes.shift()!();
    await expect.poll(() => account.bodies.length).toBe(4);
    expect(account.bodies[1]).toEqual({ a: 1, b: 2, move: null, lane: 'interactive' });
    expect(account.bodies[2]).toEqual({ ...ASKED_SECOND, lane: 'interactive' });
    expect(account.bodies[3]).toEqual({ ...ASKED_SECOND, lane: 'interactive', leave_after: 12 });
    cloud.dispose();
  });

  it('without it, asks for both at once with no mix so far, and still asks again from the seam before’s end', async () => {
    setFlags(ON);
    const account = route(twoSeams);
    const cloud = new CloudSeams({ ...account, sleep: async () => undefined, on: () => true, decode: async () => clipAudio });
    cloud.follow([pair(1, 2, null, 100), pair(2, 3, null, 220)], 0);
    await expect.poll(() => account.bodies.length).toBe(4);
    // asked before the first seam's move was known: as before, no earlier moves
    expect(account.bodies.filter((body) => body.a === 2)).toEqual([
      { a: 2, b: 3, move: null, lane: 'interactive' },
      { a: 2, b: 3, move: null, lane: 'interactive', leave_after: 12 },
    ]);
    cloud.dispose();
  });
});

describe('the export asks for the seams playback asks for', () => {
  const items = [{ song_id: 1, duration: 100 }, { song_id: 2, duration: 120 }, { song_id: 3, duration: 90 }];
  const exportDeps = (account: ReturnType<typeof route>) => ({
    ...account, inCloud: async (ids: readonly number[]) => new Set(ids), decode: async () => clipAudio as never, usual: async () => new ArrayBuffer(1), connection: null, sleep: async () => undefined,
  });

  it('with planner.mix_variety, one hand-off after another, each with the mix so far and from the seam before’s end', async () => {
    setFlags({ ...ON, 'planner.mix_variety': true });
    const exported = route(twoSeams);
    const parts = await cloudExportParts(items, exportDeps(exported), new AbortController().signal);
    expect([...parts.clips.keys()].sort()).toEqual([0, 1]);
    expect(exported.bodies).toEqual([
      { a: 1, b: 2, move: null, lane: 'standard' },
      { a: 1, b: 2, move: null, lane: 'standard' },
      { ...ASKED_SECOND, lane: 'standard' },
      { ...ASKED_SECOND, lane: 'standard', leave_after: 12 },
    ]);
    // playback over the same mix asks with the same bodies, on its own lane
    const played = route(twoSeams);
    const cloud = new CloudSeams({ ...played, sleep: async () => undefined, on: () => true, decode: async () => clipAudio });
    cloud.follow([pair(1, 2, null, 100), pair(2, 3, null, 220)], 0);
    await expect.poll(() => played.bodies.length).toBe(4);
    expect(played.bodies.map((body) => without(body, 'lane'))).toEqual(exported.bodies.map((body) => without(body, 'lane')));
    cloud.dispose();
  });

  it('without it, names the planned moves before an automatic hand-off, and still keeps a seam out of the one before', async () => {
    setFlags(ON);
    const named = [items[0], { ...items[1], seam: { settings: { move: 'echo_out' } } }, items[2]];
    const exported = route((body, count) => (body.a === 1 ? (count === 1 ? queued() : ready(80, 12, { move: 'echo_out' })) : body.leave_after === undefined ? ready(10, 4) : ready(14, 4)));
    await cloudExportParts(named, exportDeps(exported), new AbortController().signal);
    const second = exported.bodies.filter((body) => body.a === 2);
    expect(second).toEqual([
      { a: 2, b: 3, move: null, lane: 'standard', used_moves: { echo_out: 1 }, recent_moves: ['echo_out'] },
      { a: 2, b: 3, move: null, lane: 'standard', used_moves: { echo_out: 1 }, recent_moves: ['echo_out'], leave_after: 12 },
    ]);
  });
});

describe('playback and the export count the same mix (T-20261204-5237)', () => {
  const four = [{ song_id: 1, duration: 100 }, { song_id: 2, duration: 120 }, { song_id: 3, duration: 90 }, { song_id: 4, duration: 80 }];
  const pairs = [pair(1, 2, null, 100), pair(2, 3, null, 220), pair(3, 4, null, 310)];
  const answers = (body: Body): SeamAnswer => (body.a === 1 ? ready(80, 12, { techniques: ['bass_swap', 'eq_blend'] }) : body.a === 2 ? ready(14, 6, { move: 'echo_out' }) : ready(10, 4));

  it('a player that starts part way asks the hand-offs before it for their answers, in order, and names them as the export does', async () => {
    setFlags({ ...ON, 'planner.mix_variety': true });
    const exported = route(answers);
    await cloudExportParts(four, { ...exported, inCloud: async (ids: readonly number[]) => new Set(ids), decode: async () => clipAudio as never, usual: async () => new ArrayBuffer(1), connection: null, sleep: async () => undefined }, new AbortController().signal);
    const played = route(answers);
    const fetched: string[] = [];
    const cloud = new CloudSeams({ ...played, fetchBytes: async (url) => { fetched.push(url); return played.fetchBytes(url); }, sleep: async () => undefined, on: () => true, decode: async () => clipAudio });
    cloud.follow(pairs, 2);
    await expect.poll(() => played.bodies.filter((body) => body.a === 3).length).toBe(1);
    // the two before it on the standard lane, for their answers alone: no clip fetched for them
    expect(played.bodies.slice(0, 2).map((body) => [body.a, body.lane])).toEqual([[1, 'standard'], [2, 'standard']]);
    expect(played.bodies.map((body) => without(body, 'lane'))).toEqual(exported.bodies.map((body) => without(body, 'lane')));
    expect(played.bodies[2]).toMatchObject({ played: [{ move: 'bass_swap_blend', at: 100 }, { move: 'echo_out', at: 220 }], at: 310 });
    await expect.poll(() => fetched.length).toBe(1);
    cloud.dispose();
  });

  it('keys a hand-off by its second of the mix with planner.mix_variety, so the same pair twice is two hand-offs', () => {
    setFlags({ ...ON, 'planner.mix_variety': true });
    expect(pairKey(pair(1, 2, null, 100.4))).toBe(pairKey(pair(1, 2, null, 100.2)));
    expect(pairKey(pair(1, 2, null, 100))).not.toBe(pairKey(pair(1, 2, null, 300)));
    setFlags(ON);
    expect(pairKey(pair(1, 2, null, 100))).toBe(pairKey(pair(1, 2, null, 300)));
  });

  it('says a hosted hand-off waiting its turn waits for the one before it, not for a server', () => {
    const waiting = { index: 1, state: 'queued', planned_move: 'echo_out' };
    expect(seamWords(waiting).words).toBe('Echo out: waiting for a server');
    expect(seamWords({ ...waiting, in_turn: true }).words).toBe('Echo out: made once the transition before it is ready');
  });
});
