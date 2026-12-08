import { describe, expect, it, vi } from 'vitest';
import type { StemCacheIo } from './cache';
import { STEM_MODEL } from './model';
import { bandSlice, NamedStems, namedWindow, namedWindowsInJson, voiceCacheKey, voiceSpans, type Voice } from './named';
import { cutStereoWindow } from './windows';
import type { StemSeparator } from '../workers/stemsSpawn';

// Named stem windows: the stretch of a song a mashup or vocals out names, split on this device and
// kept as its voice alone. The splitter is a double that hands back the window, its voice at half.

function memoryIo() {
  const entries = new Map<string, ArrayBuffer>();
  const io: StemCacheIo = {
    write: async (key, bytes) => {
      entries.set(key, bytes.slice().buffer);
      return { ok: true };
    },
    read: async (key) => entries.get(key) ?? null,
    evict: async (key) => { entries.delete(key); },
  };
  return { entries, io };
}

/** A decoded song whose samples climb, so every slice is told apart. */
function climbing(seconds: number, sampleRate = 44_100) {
  const left = new Float32Array(Math.round(seconds * sampleRate)).map((_, index) => (index % 1000) / 2000);
  const right = left.map((value) => value * 0.5);
  return { sampleRate, numberOfChannels: 2, length: left.length, getChannelData: (channel: number) => (channel === 0 ? left : right) };
}

const voiceAt = STEM_MODEL.stems.indexOf('vocals');

/** The splitter double: every stem the window at a quarter, the voice at half. */
function splitter() {
  const calls: AbortSignal[] = [];
  const separate: StemSeparator = vi.fn(async (channels, options) => {
    if (options?.signal) calls.push(options.signal);
    const stems = Array.from({ length: STEM_MODEL.stems.length * 2 }, (_, plane) => {
      const scale = Math.floor(plane / 2) === voiceAt ? 0.5 : 0.25;
      return channels[plane % 2].map((value: number) => value * scale);
    });
    return { backend: 'wasm' as const, implementation: STEM_MODEL.implementation, stems };
  });
  return { separate, calls };
}

const scope = { workspaceId: 'w1', shared: false };

describe('named stem windows', () => {
  it('names a window in whole milliseconds, once per stretch, and reads them from a script without parsing it', () => {
    expect(namedWindow({ song: 3, role: 'stem', start: 8.0004, duration: 6 })).toEqual({ songId: 3, startMs: 8000, endMs: 14000 });
    expect(namedWindow({ song: 3, role: 'mix' })).toBeNull();
    const part = (song: number, stem: string, start: number) => ({ source: { song, role: 'stem', stem, window: { start, duration: 6 } } });
    const script = { a: part(1, 'vocals', 8), b: { source: { song: 2, role: 'mix' } }, extras: [{ source: { song: 1, role: 'mix' } }, part(2, 'band', 0), part(1, 'vocals', 8)] };
    expect(namedWindowsInJson(script)).toEqual([{ songId: 1, startMs: 8000, endMs: 14000 }, { songId: 2, startMs: 0, endMs: 6000 }]);
    expect(namedWindowsInJson(null)).toEqual([]);
    expect(voiceCacheKey({ songId: 1 }, { songId: 1, startMs: 8000, endMs: 14000 }, scope)).toMatch(/^stems-v1-w1:1-.+-8000-14000-44100-vocals$/);
  });

  it('makes the band the window as the splitter was fed it, less the voice, at any device rate', () => {
    for (const rate of [44_100, 48_000]) {
      const audio = climbing(3, rate);
      const window = { role: 'named' as const, startMs: 500, endMs: 2500 };
      const mix = cutStereoWindow(audio, window, 44_100);
      const voice: Voice = { startMs: 500, endMs: 2500, sampleRate: 44_100, channels: [mix[0].map((v) => v * 0.5), mix[1].map((v) => v * 0.5)] };
      const [left, right] = bandSlice(audio, voice, 100, 1100);
      expect(left).toHaveLength(1000);
      for (const at of [0, 333, 999]) {
        expect(left[at]).toBeCloseTo(mix[0][100 + at] * 0.5, 6);
        expect(right[at]).toBeCloseTo(mix[1][100 + at] * 0.5, 6);
      }
    }
  });

  it('splits a window once however many ask, keeps only its voice, and finds it in the cache next time', async () => {
    const { separate } = splitter();
    const { entries, io } = memoryIo();
    const stems = new NamedStems({ separate, canRun: () => ({ ok: true }), scope, io });
    const audio = climbing(4);
    const window = { songId: 1, startMs: 1000, endMs: 3000 };
    const [one, two] = await Promise.all([stems.voice({ songId: 1 }, audio, window), stems.voice({ songId: 1 }, audio, window)]);
    expect(separate).toHaveBeenCalledTimes(1);
    expect(one).toBe(two);
    expect(one?.channels).toHaveLength(2);
    expect(one?.channels[0]).toHaveLength(2 * 44_100);
    expect(one?.channels[0][500]).toBeCloseTo(audio.getChannelData(0)[44_100 + 500] * 0.5, 6);
    expect(stems.held(window)).toBe(one);
    expect([...entries.keys()]).toEqual([voiceCacheKey({ songId: 1 }, window, scope)]);
    // another visit: from the cache, never split again
    const again = new NamedStems({ separate, canRun: () => ({ ok: true }), scope, io });
    const cached = await again.voice({ songId: 1 }, audio, window);
    expect(separate).toHaveBeenCalledTimes(1);
    expect(cached?.channels[0][500]).toBeCloseTo(one!.channels[0][500], 3);
    expect(voiceSpans(cached!).length).toBeGreaterThan(0);
  });

  it('splits nothing on a device whose gate says no, and cancels a split nobody waits for', async () => {
    const { separate, calls } = splitter();
    const gated = new NamedStems({ separate, canRun: () => ({ ok: false, why: 'not measured here' }), scope, io: memoryIo().io });
    expect(gated.cannotSplit()).toBe('not measured here');
    expect(await gated.voice({ songId: 1 }, climbing(2), { songId: 1, startMs: 0, endMs: 1000 })).toBeNull();
    expect(separate).not.toHaveBeenCalled();
    const slow: StemSeparator = (_channels, options) => new Promise((_, reject) => {
      if (options?.signal) calls.push(options.signal);
      options?.signal?.addEventListener('abort', () => reject(Object.assign(new Error('cancelled'), { name: 'AbortError' })));
    });
    const stems = new NamedStems({ separate: slow, canRun: () => ({ ok: true }), scope, io: memoryIo().io });
    const controller = new AbortController();
    const asked = stems.voice({ songId: 1 }, climbing(2), { songId: 1, startMs: 0, endMs: 1000 }, controller.signal);
    await new Promise((done) => setTimeout(done, 0));
    expect(calls).toHaveLength(1);
    controller.abort();
    expect(await asked).toBeNull();
    expect(calls[0].aborted).toBe(true);
  });
});
