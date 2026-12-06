import { describe, expect, it, vi } from 'vitest';
import type { StemCacheIo } from './cache';
import { StemPrefetcher, type HeldAudio, type StemPrefetcherOptions } from './prefetch';
import type { AudioLike, StemSongRef } from './windows';
import type { StemSeparator } from '../workers/stemsSpawn';
import { ownFileSha } from '../../cloud/stems/usePlayerStems';
import type { ResolvedTrack } from '../../media';

// cloud.shared_stems (T-20261124-b3c7): two accounts on one browser share the player's stems by
// the file's content hash, read only for a hash the account proved and written under it only
// from bytes proven to be that file. One store stands for the browser's own storage.

const SHA = 'a'.repeat(64);
const OTHER = 'b'.repeat(64);
/** Each song's own file: 7 is SHA, 8 another. */
const shaOf = (songId: number) => (songId === 7 ? SHA : 'c'.repeat(64));
const songs: StemSongRef[] = [{ songId: 7, durationS: 2 }, { songId: 8, durationS: 2 }];

function browserStore() {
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

const audio = (): AudioLike => {
  const data = new Float32Array(44100 * 2).fill(0.25);
  return { sampleRate: 44100, numberOfChannels: 1, length: data.length, getChannelData: () => data };
};

const passThrough: StemSeparator = async (channels) => ({
  backend: 'wasm',
  implementation: 'htdemucs-onnx-v1',
  stems: Array.from({ length: 8 }, (_, plane) => channels[plane % 2].slice()),
});

function account(workspaceId: string, io: StemCacheIo, options: Partial<StemPrefetcherOptions> = {}) {
  const separate = vi.fn(passThrough);
  const getAudio = vi.fn(async (songId: number): Promise<AudioLike | HeldAudio | null> => ({ audio: audio(), sha: shaOf(songId) }));
  const prefetcher = new StemPrefetcher({
    separate,
    getAudio,
    scope: { workspaceId, shared: true },
    provenHash: async (songId) => shaOf(songId),
    io,
    guard: { arm: () => undefined, disarm: () => undefined },
    document: null,
    transitions: 1,
    ...options,
  });
  return { prefetcher, separate, getAudio };
}

async function settled(prefetcher: StemPrefetcher): Promise<void> {
  await vi.waitFor(() => {
    const windows = prefetcher.state.get().windows;
    expect(windows.length).toBeGreaterThan(0);
    expect(windows.every((entry) => entry.status.state === 'ready')).toBe(true);
  });
}

describe('stems shared between accounts on one browser', () => {
  it('a second account reuses the first one\'s stems for a file both proved, splitting nothing', async () => {
    const browser = browserStore();
    const first = account('ws-a', browser.io);
    first.prefetcher.plan(songs, 0);
    await settled(first.prefetcher);
    expect(first.separate).toHaveBeenCalledTimes(2);
    expect([...browser.entries.keys()].every((key) => key.includes(shaOf(7)) || key.includes(shaOf(8)))).toBe(true);

    const second = account('ws-b', browser.io);
    second.prefetcher.plan(songs, 0);
    await settled(second.prefetcher);
    expect(second.separate).not.toHaveBeenCalled();
    expect(second.getAudio).not.toHaveBeenCalled();
    // the seam path reads them too, even after the song is planned again
    second.prefetcher.plan(songs, 0);
    const window = second.prefetcher.state.get().windows[0].window;
    expect(await second.prefetcher.readStems(7, window)).not.toBeNull();
  });

  it('stems split from a hosted copy this device never hashed stay the account\'s own', async () => {
    const browser = browserStore();
    const first = account('ws-a', browser.io, { getAudio: vi.fn(async () => audio()) });
    first.prefetcher.plan(songs, 0);
    await settled(first.prefetcher);
    expect([...browser.entries.keys()].every((key) => key.includes('ws-a:'))).toBe(true);
    // the same account still finds them under its own key and splits nothing again
    const again = account('ws-a', browser.io, { getAudio: vi.fn(async () => audio()) });
    again.prefetcher.plan(songs, 0);
    await settled(again.prefetcher);
    expect(again.separate).not.toHaveBeenCalled();

    const second = account('ws-b', browser.io);
    second.prefetcher.plan(songs, 0);
    await settled(second.prefetcher);
    expect(second.separate).toHaveBeenCalledTimes(2);
  });

  it('bytes proven to be another file are never written under this song\'s hash', async () => {
    const browser = browserStore();
    const first = account('ws-a', browser.io, { getAudio: vi.fn(async () => ({ audio: audio(), sha: OTHER })) });
    first.prefetcher.plan(songs, 0);
    await settled(first.prefetcher);
    expect([...browser.entries.keys()].every((key) => key.includes('ws-a:'))).toBe(true);
    expect([...browser.entries.keys()].some((key) => key.includes(OTHER))).toBe(false);
  });

  it('an account that has not proven the file reads nothing shared', async () => {
    const browser = browserStore();
    const first = account('ws-a', browser.io);
    first.prefetcher.plan(songs, 0);
    await settled(first.prefetcher);
    const second = account('ws-b', browser.io, { provenHash: async () => null });
    second.prefetcher.plan(songs, 0);
    await settled(second.prefetcher);
    expect(second.separate).toHaveBeenCalledTimes(2);
    const window = second.prefetcher.state.get().windows[0].window;
    expect([...browser.entries.keys()].filter((key) => key.includes('ws-b:'))).toHaveLength(2);
    expect(await second.prefetcher.readStems(7, window)).not.toBeNull();
  });

  it('with sharing off every account keeps its own, as before', async () => {
    const browser = browserStore();
    const off = { scope: { workspaceId: 'ws-a', shared: false } };
    const first = account('ws-a', browser.io, off);
    first.prefetcher.plan(songs, 0);
    await settled(first.prefetcher);
    expect([...browser.entries.keys()].every((key) => key.includes('ws-a:'))).toBe(true);
    const second = account('ws-b', browser.io, { scope: { workspaceId: 'ws-b', shared: false } });
    second.prefetcher.plan(songs, 0);
    await settled(second.prefetcher);
    expect(second.separate).toHaveBeenCalledTimes(2);
  });
});

describe('the hash a played file proves', () => {
  const track = (over: Partial<ResolvedTrack> = {}): ResolvedTrack => ({
    id: 7,
    data: async () => new ArrayBuffer(0),
    held: { songId: 7, sha: SHA, proven: true },
    ...over,
  });

  it('is the song\'s own file on this device', () => {
    expect(ownFileSha(track(), 7, true)).toBe(SHA);
    expect(ownFileSha(track({ source: 'device' }), 7, false)).toBe(SHA);
  });

  it('is never a hosted copy, another version\'s file, or nothing', () => {
    expect(ownFileSha(track({ source: 'hosted' }), 7, false)).toBeNull();
    expect(ownFileSha(track({ held: { songId: 9, sha: SHA, proven: true } }), 7, false)).toBeNull();
    expect(ownFileSha(track({ held: undefined }), 7, false)).toBeNull();
    expect(ownFileSha(null, 7, false)).toBeNull();
  });

  it('is not proven before the bytes are read when it came from the fingerprint memo', () => {
    const remembered = track({ held: { songId: 7, sha: SHA, proven: false } });
    expect(ownFileSha(remembered, 7, true)).toBeNull();
    // once read, the resolver has checked those bytes against it
    expect(ownFileSha(remembered, 7, false)).toBe(SHA);
  });
});
