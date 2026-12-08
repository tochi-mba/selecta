import type { Api } from '../cloud/api';
import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { configureConnection } from '../cloud/connection';
import { setFlags } from '../flags';
import { usePlaybackDevice } from './usePlaybackDevice';
import { SessionState, Speaker } from './playbackWire';

// devices.background_play: the speaker says at once when its page hides or shows, the session
// hears "background" while it is hidden, and a lease that ran out while the page slept is asked
// about once before the music stops.

let visibility: DocumentVisibilityState = 'visible';
beforeEach(() => {
  configureConnection({ reset: true, probe: async () => true });
  visibility = 'visible';
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => visibility });
});
afterEach(() => {
  delete (document as { visibilityState?: unknown }).visibilityState;
});

const show = (next: DocumentVisibilityState) => {
  visibility = next;
  document.dispatchEvent(new Event('visibilitychange'));
};

const now = () => Date.now() / 1000;
const session = (over: Partial<SessionState> = {}): SessionState => ({
  mix_revision_id: null, song_index: 1, offset_ms: 0, anchor_at: now(), state: 'playing',
  active_device_id: 'd1', lease_expires_at: now() + 60, seq: 3, fence: 2, ...over,
});

const speaker = (): Speaker => ({
  start: vi.fn(async () => undefined), stop: vi.fn(), pause: vi.fn(), resume: vi.fn(), setVolume: vi.fn(),
  position: () => ({ song_index: 1, offset_ms: 2_000, state: 'playing' }), active: () => true,
  state: () => ({ phase: 'playing', output: { status: 'output_unverified' } }),
});

function harness(lease: () => number, gate: Promise<void> = Promise.resolve()) {
  const beats: Record<string, unknown>[] = [];
  const reads: string[] = [];
  let held = lease();
  const api = (async (path: string, init?: RequestInit) => {
    if (path === '/devices') return { device: { id: 'd1', name: 'Phone', kind: 'phone', signed_in: true, this_device: true, poor_speaker: false, last_seen_at: 0, warnings: [] }, notice: null };
    if (path === '/playback/reconnect') { await gate; return { action: 'continue', session: session({ lease_expires_at: held }), message: null }; }
    if (path.startsWith('/playback/session')) {
      reads.push(path);
      return { session: session({ lease_expires_at: held }), speaker: 'here', speaker_device_id: 'd1', speaker_name: 'Phone', ask_before_playing_here: false, server_time: now() };
    }
    if (path === '/playback/heartbeat') {
      const body = JSON.parse(String(init?.body));
      beats.push({ ...body, keepalive: init?.keepalive === true });
      held = now() + (body.background ? 150 : 20);
      return { outcome: 'renewed', session: session({ lease_expires_at: held }), server_time: now() };
    }
    throw new Error(`unexpected ${path}`);
  }) as Api;
  return { api, beats, reads };
}

describe('a speaker whose page hides and shows', () => {
  it('says so at once, in the background while hidden and back when shown', async () => {
    const { api, beats, reads } = harness(() => now() + 60);
    const sound = speaker();
    const hook = renderHook(() => usePlaybackDevice({ api, workspaceId: 'ws-hide', speaker: sound }));
    try {
      await waitFor(() => expect(hook.result.current.isSpeaker()).toBe(true));
      act(() => show('hidden'));
      await waitFor(() => expect(beats.some((beat) => beat.background === true)).toBe(true));
      const readsBefore = reads.length;
      act(() => show('visible'));
      await waitFor(() => expect(beats.at(-1)).toMatchObject({ background: false, song_index: 1, offset_ms: 2_000 }));
      await waitFor(() => expect(reads.length).toBeGreaterThan(readsBefore));
      expect(sound.stop).not.toHaveBeenCalled();
    } finally { hook.unmount(); }
  });

  it('asks the session once about a lease that ran out while it slept, and plays on when renewed', async () => {
    let open!: () => void;
    const gate = new Promise<void>((resolve) => { open = resolve; });
    // the lease it comes back to has already run out: the page slept past it
    const { api, beats } = harness(() => now() - 1, gate);
    const sound = speaker();
    const hook = renderHook(() => usePlaybackDevice({ api, workspaceId: 'ws-slept', speaker: sound }));
    try {
      await waitFor(() => expect(hook.result.current.device).not.toBeNull());
      act(() => show('hidden'));
      open();
      await waitFor(() => expect(hook.result.current.isSpeaker()).toBe(true));
      // the one heartbeat that asks, sent from the lease check, not the five-second timer
      await waitFor(() => expect(beats.length).toBeGreaterThan(0), { timeout: 3000 });
      expect(beats[0]).toMatchObject({ background: true });
      // renewed: nothing stopped, and nothing says the lease was lost
      await act(async () => { await new Promise((resolve) => setTimeout(resolve, 1_200)); });
      expect(sound.stop).not.toHaveBeenCalled();
      expect(hook.result.current.isSpeaker()).toBe(true);
      expect(hook.result.current.message).not.toContain('could not renew');
    } finally { hook.unmount(); }
  });

  it('sends nothing new with the flag off', async () => {
    setFlags({ 'devices.background_play': false });
    const { api, beats } = harness(() => now() + 60);
    const hook = renderHook(() => usePlaybackDevice({ api, workspaceId: 'ws-off', speaker: speaker() }));
    try {
      await waitFor(() => expect(hook.result.current.isSpeaker()).toBe(true));
      act(() => show('hidden'));
      await act(async () => { await new Promise((resolve) => setTimeout(resolve, 200)); });
      expect(beats).toHaveLength(0);
    } finally { hook.unmount(); }
  });
});
