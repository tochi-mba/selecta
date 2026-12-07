import type { Api } from '../cloud/api';
import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { audioTab } from './audioTab';
import { usePlaybackDevice } from './usePlaybackDevice';
import { SessionState, Speaker } from './playbackWire';

// Staging, 2026-11-30, two tabs of one browser: "The tab that was playing closed. Carry on here"
// stayed on screen while that same tab was playing. The line is the hook's `carryOn`; it must go
// the moment this tab makes the sound, whichever way the sound started here.

/** Web Locks as the browser does them (the same fake as audioTab.test.ts). */
function fakeLocks() {
  const held = new Map<string, Promise<unknown>>();
  const queue = new Map<string, (() => void)[]>();
  const run = (name: string, body: (lock: unknown) => Promise<unknown>) => {
    const done = body({ name }).finally(() => {
      held.delete(name);
      queue.get(name)?.shift()?.();
    });
    held.set(name, done);
    return done;
  };
  return {
    request: (name: string, options: { ifAvailable?: boolean; signal?: AbortSignal }, body: (lock: unknown) => Promise<unknown>) => {
      if (!held.has(name)) return run(name, body);
      if (options.ifAvailable) return body(null);
      return new Promise((resolve, reject) => {
        const go = () => resolve(run(name, body));
        queue.set(name, [...(queue.get(name) ?? []), go]);
        options.signal?.addEventListener('abort', () => { queue.set(name, (queue.get(name) ?? []).filter((one) => one !== go)); reject(new Error('aborted')); });
      });
    },
  };
}

const now = () => Date.now() / 1000;
const playing = (): SessionState => ({
  mix_revision_id: null, song_index: 1, offset_ms: 5_000, anchor_at: now(), state: 'playing',
  active_device_id: 'd1', lease_expires_at: now() + 60, seq: 3,
});
const quiet = (): Speaker => ({
  start: vi.fn(async () => undefined), stop: vi.fn(), pause: vi.fn(), resume: vi.fn(),
  position: () => ({ song_index: 1, offset_ms: 5_000, state: 'playing' }), active: () => true,
});

afterEach(() => { Reflect.deleteProperty(navigator, 'locks'); });

describe('the carry-on line (F39) never outlives this tab playing', () => {
  it('goes when this tab starts making the sound by itself, not only on a press of Carry on here', async () => {
    const locks = fakeLocks();
    Object.defineProperty(navigator, 'locks', { value: locks, configurable: true });
    const workspaceId = 'ws-carry-on';
    // another tab of this browser makes the sound
    const other = audioTab(workspaceId, { locks, channel: null });
    expect(await other.claim(false)).toBe(true);
    const api = (async (path: string) => {
      if (path === '/devices') return { device: { id: 'd1', name: 'Chrome on Mac', kind: 'laptop', signed_in: true, this_device: true, poor_speaker: false, last_seen_at: now(), warnings: [] }, notice: null };
      if (path === '/playback/reconnect') return { action: 'continue', session: playing(), message: null };
      if (path.startsWith('/playback/session')) return { session: playing(), speaker: 'here', speaker_device_id: 'd1', speaker_name: 'Chrome on Mac', ask_before_playing_here: false, server_time: now() };
      if (path === '/playback/heartbeat') return { outcome: 'ok', session: playing(), server_time: now() };
      throw new Error(`unexpected ${path}`);
    }) as Api;
    const first = quiet();
    const hook = renderHook(({ speaker }) => usePlaybackDevice({ api, workspaceId, speaker }), { initialProps: { speaker: first } });
    try {
      await waitFor(() => expect(hook.result.current.otherTab).toBe(true));
      // that tab closes; this one has had no press, so it offers to carry on
      act(() => other.release());
      await waitFor(() => expect(hook.result.current.carryOn).toBe(true));
      // the sound starts here by another path (a new player made by a press reconnects and plays)
      const second = quiet();
      hook.rerender({ speaker: second });
      await waitFor(() => expect(second.start).toHaveBeenCalled());
      await waitFor(() => expect(hook.result.current.isSpeaker()).toBe(true));
      expect(hook.result.current.carryOn).toBe(false);
      expect(hook.result.current.otherTab).toBe(false);
    } finally { hook.unmount(); }
  });

  it('tells the session it is paused here while it offers Carry on here (T-20261125-ecab)', async () => {
    const locks = fakeLocks();
    Object.defineProperty(navigator, 'locks', { value: locks, configurable: true });
    const workspaceId = 'ws-carry-on-paused';
    // a reloaded speaker: the old document's lock still lingers for a moment
    const lingering = audioTab(workspaceId, { locks, channel: null });
    expect(await lingering.claim(false)).toBe(true);
    const beats: { state?: string }[] = [];
    const api = (async (path: string, init?: RequestInit) => {
      if (path === '/devices') return { device: { id: 'd1', name: 'Chrome on Mac', kind: 'laptop', signed_in: true, this_device: true, poor_speaker: false, last_seen_at: now(), warnings: [] }, notice: null };
      if (path === '/playback/reconnect') return { action: 'continue', session: playing(), message: null };
      if (path.startsWith('/playback/session')) return { session: playing(), speaker: 'here', speaker_device_id: 'd1', speaker_name: 'Chrome on Mac', ask_before_playing_here: false, server_time: now() };
      if (path === '/playback/heartbeat') { beats.push(JSON.parse(String(init?.body ?? '{}'))); return { outcome: 'ok', session: playing(), server_time: now() }; }
      throw new Error(`unexpected ${path}`);
    }) as Api;
    // the reloaded page has had no press, so it can only offer to carry on
    const speaker = quiet();
    const hook = renderHook(() => usePlaybackDevice({ api, workspaceId, speaker }));
    try {
      await waitFor(() => expect(hook.result.current.otherTab).toBe(true));
      act(() => lingering.release());
      await waitFor(() => expect(hook.result.current.carryOn).toBe(true));
      await waitFor(() => expect(beats.some((beat) => beat.state === 'paused')).toBe(true));
    } finally { hook.unmount(); }
  });
});
