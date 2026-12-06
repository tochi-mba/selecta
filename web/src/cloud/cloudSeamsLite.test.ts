import { afterEach, describe, expect, it, vi } from 'vitest';
import type { SeamAbilities } from '../dsp/seamScript';
import type { Request } from './accountFacts';
import type { AccountSeamAsk } from './accountSeams';
import { CloudSeams, gainOf, type CloudPair, type SeamAnswer } from './cloudSeams';

// cloud.data_saver (T-20261125-5dc9): on a phone plan the cloud seams player asks for compressed
// copies (`lite`), plays each song and clip from its copy where it has one and this browser
// decodes copies at their sources' sample positions (liteProbe.ts), and lossless otherwise. A clip
// plays next to a song from either of its files.

const RATE = 48_000;
const ABLE: SeamAbilities = { beatmatch: { ok: true }, eqFilters: { ok: true }, stretch: { ok: true }, stems: { ok: false, reason: 'no stems' }, echo: { ok: true } };
const LEVELS = { a_gain_db: -4.25, b_gain_db: -1.5 };
const SHA = { a: 'a'.repeat(64), b: 'b'.repeat(64), clip: 'c'.repeat(64), liteA: '1'.repeat(64), liteB: '2'.repeat(64), liteClip: '3'.repeat(64) };

type Audio = { length: number; duration: number; sampleRate: number; numberOfChannels: number; getChannelData(channel: number): Float32Array };
const audioOf = (seconds: number): Audio => {
  const data = new Float32Array(Math.round(seconds * RATE));
  return { length: data.length, duration: data.length / RATE, sampleRate: RATE, numberOfChannels: 2, getChannelData: () => data };
};

const lite = (name: 'liteA' | 'liteB' | 'liteClip', file: string) => ({ url: `https://r2.test/${file}.opus?sig=1`, sha256: SHA[name] });
function answer(copies: { a?: boolean; b?: boolean; clip?: boolean }): SeamAnswer {
  return {
    state: 'ready', move: 'blend', passed: true, fell_back: false, levels: LEVELS,
    files: {
      a: { url: 'https://r2.test/a.flac?sig=1', sha256: SHA.a, sample_rate: 44_100, seconds: 30, lite: copies.a ? lite('liteA', 'a') : null },
      b: { url: 'https://r2.test/b.flac?sig=1', sha256: SHA.b, sample_rate: 44_100, seconds: 30, lite: copies.b ? lite('liteB', 'b') : null },
    },
    clip: {
      url: 'https://r2.test/clip.flac?sig=1', sha256: SHA.clip, a_source_start: 20, b_source_end: 4, seconds: 6, sample_rate: 44_100,
      switch_at: 3, b_warp: null, lite: copies.clip ? lite('liteClip', 'clip') : null,
    },
  };
}

/** The seams route and the signed links: each URL's bytes hash to the file it names. */
function player(made: SeamAnswer, options: { wanted?: boolean; plays?: boolean } = {}) {
  const asked: Record<string, unknown>[] = [];
  const request = (async (_path: string, init?: RequestInit) => {
    asked.push(JSON.parse(String(init?.body)) as Record<string, unknown>);
    return made;
  }) as Request;
  const hashes = new WeakMap<ArrayBuffer, string>();
  const fetched: string[] = [];
  const byUrl: Record<string, string> = {
    'https://r2.test/a.flac?sig=1': SHA.a, 'https://r2.test/b.flac?sig=1': SHA.b, 'https://r2.test/clip.flac?sig=1': SHA.clip,
    'https://r2.test/a.opus?sig=1': SHA.liteA, 'https://r2.test/b.opus?sig=1': SHA.liteB, 'https://r2.test/clip.opus?sig=1': SHA.liteClip,
  };
  const fetchBytes = async (url: string) => {
    fetched.push(url);
    const bytes = new ArrayBuffer(8);
    hashes.set(bytes, byUrl[url] ?? '');
    return bytes;
  };
  const canPlayLite = vi.fn(async () => options.plays ?? true);
  const cloud = new CloudSeams({
    request, fetchBytes, sha256: async (bytes) => hashes.get(bytes) ?? '', sleep: async () => undefined, on: () => true,
    decode: async () => audioOf(6), heard: () => null, lite: () => options.wanted ?? true, canPlayLite,
  });
  return { cloud, asked, fetched, canPlayLite };
}

const pair = (a: number, b: number): CloudPair => ({ a, b, move: null });
const ask = (from: Audio, to: Audio): AccountSeamAsk => ({ fromIndex: 0, toIndex: 1, fromSeconds: 200, toSeconds: 30, settings: {}, abilities: ABLE, from: from as never, to: to as never });

afterEach(() => vi.useRealTimers());

describe('compressed copies on a phone plan (cloud.data_saver)', () => {
  it('asks for copies, plays each song and the clip from its copy, and the clip plays between them', async () => {
    const { cloud, asked, fetched } = player(answer({ a: true, b: true, clip: true }));
    cloud.follow([pair(1, 2)], 0);
    const a = await cloud.songAt(0, 1, async () => null);
    const b = await cloud.songAt(1, 2, async () => null);
    expect(asked[0]).toMatchObject({ a: 1, b: 2, lite: true });
    expect(a).toMatchObject({ id: `cloud:${SHA.liteA}`, source: 'hosted', level: gainOf(-4.25) });
    expect(b).toMatchObject({ id: `cloud:${SHA.liteB}`, level: gainOf(-1.5) });
    await a!.data();
    expect(fetched).toContain('https://r2.test/a.opus?sig=1');
    const [from, to] = [audioOf(30), audioOf(30)];
    cloud.noteDecoded(a!.id, from);
    cloud.noteDecoded(b!.id, to);
    const planned = await cloud.planned(ask(from, to));
    expect(planned && 'schedule' in planned).toBe(true);
    expect(fetched).toContain('https://r2.test/clip.opus?sig=1');
    expect(fetched).not.toContain('https://r2.test/clip.flac?sig=1');
    cloud.dispose();
  });

  it('plays a song whose copy is not made yet from its lossless file, next to the clip’s copy', async () => {
    const { cloud, fetched } = player(answer({ a: false, b: true, clip: true }));
    cloud.follow([pair(1, 2)], 0);
    const a = await cloud.songAt(0, 1, async () => null);
    const b = await cloud.songAt(1, 2, async () => null);
    expect(a!.id).toBe(`cloud:${SHA.a}`);
    expect(b!.id).toBe(`cloud:${SHA.liteB}`);
    await a!.data();
    expect(fetched).toContain('https://r2.test/a.flac?sig=1');
    const [from, to] = [audioOf(30), audioOf(30)];
    cloud.noteDecoded(a!.id, from);
    cloud.noteDecoded(b!.id, to);
    const planned = await cloud.planned(ask(from, to));
    expect(planned && 'schedule' in planned).toBe(true);
    cloud.dispose();
  });

  it('plays lossless, and asks for no copies, where this browser does not decode them exactly', async () => {
    const { cloud, asked, fetched, canPlayLite } = player(answer({ a: true, b: true, clip: true }), { plays: false });
    cloud.follow([pair(1, 2)], 0);
    const a = await cloud.songAt(0, 1, async () => null);
    expect(a!.id).toBe(`cloud:${SHA.a}`);
    expect(asked.every((body) => !('lite' in body))).toBe(true);
    const [from, to] = [audioOf(30), audioOf(30)];
    cloud.noteDecoded(a!.id, from);
    cloud.noteDecoded(`cloud:${SHA.b}`, to);
    await cloud.planned(ask(from, to));
    expect(fetched).toContain('https://r2.test/clip.flac?sig=1');
    expect(fetched.some((url) => url.endsWith('.opus?sig=1'))).toBe(false);
    expect(canPlayLite).toHaveBeenCalledTimes(1);
    cloud.dispose();
  });

  it('never checks or asks while data saver is not wanted: lossless, as before', async () => {
    const { cloud, asked, canPlayLite } = player(answer({ a: true, b: true, clip: true }), { wanted: false });
    cloud.follow([pair(1, 2)], 0);
    const a = await cloud.songAt(0, 1, async () => null);
    expect(a!.id).toBe(`cloud:${SHA.a}`);
    expect(Object.keys(asked[0])).toEqual(['a', 'b', 'move', 'lane']);
    expect(canPlayLite).not.toHaveBeenCalled();
    cloud.dispose();
  });

  it('refuses a clip next to a song decoded from a file it was not made from', async () => {
    const { cloud } = player(answer({ a: true, b: true, clip: true }));
    cloud.follow([pair(1, 2)], 0);
    await cloud.songAt(0, 1, async () => null);
    const [from, to] = [audioOf(30), audioOf(30)];
    cloud.noteDecoded(`cloud:${'9'.repeat(64)}`, from);
    cloud.noteDecoded(`cloud:${SHA.liteB}`, to);
    expect(await cloud.planned(ask(from, to))).toEqual({ declined: expect.stringMatching(/not playing from its file/) });
    cloud.dispose();
  });
});
