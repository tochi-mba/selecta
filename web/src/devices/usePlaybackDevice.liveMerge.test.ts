import type { Api } from '../cloud/api';
import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { usePlaybackDevice } from './usePlaybackDevice';
import { SessionState, Speaker } from './playbackWire';

// cloud.live_merge on a remote speaker: another device changes the session's programme (a song
// removed before the playing one, or the playing one itself). The speaker follows the session by
// merging: the song playing is found by its id and plays on, never started again.

afterEach(() => setFlags(null));

const programmeOf = (ids: number[]) => ids.map((song_id) => ({ song_id, sha256: 'a'.repeat(64) }));

/** A speaker playing song 2, the second of [1, 2, 3], and a session another device changes. */
function speakerFollowing() {
  const clock = Date.now() / 1000;
  const live = { seq: 4, programme: programmeOf([1, 2, 3]), index: 1 };
  const session = (): SessionState => ({
    mix_revision_id: null, song_index: live.index, offset_ms: 400, anchor_at: clock, state: 'playing',
    active_device_id: 'd1', lease_expires_at: clock + 60, seq: live.seq, programme: live.programme,
  });
  const speaker: Speaker = {
    start: vi.fn(async () => undefined), stop: vi.fn(), pause: vi.fn(), resume: vi.fn(),
    position: () => ({ song_index: 1, offset_ms: 400, state: 'playing' }),
    currentSongId: () => 2,
    detached: () => false,
    active: () => true,
  };
  const api = (async (path: string) => {
    if (path === '/devices') return { device: { id: 'd1', name: 'Laptop', kind: 'laptop', signed_in: true, this_device: true, poor_speaker: false, last_seen_at: clock, warnings: [] }, notice: null };
    if (path === '/playback/reconnect') return { action: 'continue', session: session(), message: null };
    if (path.startsWith('/playback/session')) return { session: session(), speaker: 'here', speaker_device_id: 'd1', speaker_name: 'Laptop', ask_before_playing_here: false, server_time: clock };
    if (path === '/playback/heartbeat') return { outcome: 'accepted', session: session(), server_time: clock };
    throw new Error(`unexpected ${path}`);
  }) as Api;
  const change = (ids: number[], index: number) => { live.seq += 1; live.programme = programmeOf(ids); live.index = index; };
  return { api, speaker, change };
}

describe('a remote speaker following a changed programme (cloud.live_merge)', () => {
  it('a song removed before the playing one moves its place, and the music plays on', async () => {
    const { api, speaker, change } = speakerFollowing();
    const hook = renderHook(() => usePlaybackDevice({ api, workspaceId: 'ws-merge-before', speaker }));
    try {
      await waitFor(() => expect(speaker.start).toHaveBeenCalledTimes(1));
      change([2, 3], 0);
      await act(async () => { await hook.result.current.refreshSession(); });
      expect(hook.result.current.view?.session?.seq).toBe(5);
      expect(speaker.start).toHaveBeenCalledTimes(1);
    } finally { hook.unmount(); }
  });

  it('the playing song removed from the programme plays out rather than starting the next at its place', async () => {
    const { api, speaker, change } = speakerFollowing();
    const hook = renderHook(() => usePlaybackDevice({ api, workspaceId: 'ws-merge-removed', speaker }));
    try {
      await waitFor(() => expect(speaker.start).toHaveBeenCalledTimes(1));
      change([1, 3], 1);
      await act(async () => { await hook.result.current.refreshSession(); });
      expect(hook.result.current.view?.session?.seq).toBe(5);
      expect(speaker.start).toHaveBeenCalledTimes(1);
    } finally { hook.unmount(); }
  });

  it('a skip from another device still moves the music', async () => {
    const { api, speaker, change } = speakerFollowing();
    const hook = renderHook(() => usePlaybackDevice({ api, workspaceId: 'ws-merge-skip', speaker }));
    try {
      await waitFor(() => expect(speaker.start).toHaveBeenCalledTimes(1));
      change([1, 2, 3], 2);
      await act(async () => { await hook.result.current.refreshSession(); });
      expect(speaker.start).toHaveBeenCalledTimes(2);
      expect(speaker.start).toHaveBeenLastCalledWith(2, expect.any(Number), true);
    } finally { hook.unmount(); }
  });

  it('with the flag off, the speaker starts again where the session says, as before', async () => {
    setFlags({ 'cloud.live_merge': false });
    const { api, speaker, change } = speakerFollowing();
    const hook = renderHook(() => usePlaybackDevice({ api, workspaceId: 'ws-merge-off', speaker }));
    try {
      await waitFor(() => expect(speaker.start).toHaveBeenCalledTimes(1));
      change([2, 3], 0);
      await act(async () => { await hook.result.current.refreshSession(); });
      expect(speaker.start).toHaveBeenCalledTimes(2);
      expect(speaker.start).toHaveBeenLastCalledWith(0, expect.any(Number), true);
    } finally { hook.unmount(); }
  });
});
