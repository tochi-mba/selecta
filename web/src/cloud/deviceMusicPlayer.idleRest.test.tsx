import type { Api } from './api';
import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import type { SessionState } from '../devices/usePlaybackDevice';
import { setFlags } from '../flags';
import { IDLE_REST_FLAG, useLocalFirstPlayer } from './deviceMusicPlayer';

// `cloud.idle_rest`: the player position is drawn again twice a second only while there is a clock
// to follow. Counted here as renders of the hook over a stretch of real time.

const DEVICE = { id: 'here', name: 'This browser', kind: 'laptop', signed_in: true, this_device: true, poor_speaker: false, last_seen_at: 0, warnings: [] };
const session = (state: SessionState['state']): SessionState => ({
  mix_revision_id: null, song_index: 0, offset_ms: 0, anchor_at: 1000, state, active_device_id: 'tablet', lease_expires_at: 1020, seq: 1,
});

/** The account as a device with nothing to say sees it; `playing` is the session on another device. */
function apiWith(playing: () => SessionState | null): Api {
  return (async (path: string) => {
    if (path === '/devices') return { device: DEVICE, notice: null };
    if (path === '/playback/reconnect') return { action: 'none', session: playing(), message: null };
    if (path.startsWith('/playback/session')) {
      const now = playing();
      return { session: now, speaker: now ? 'elsewhere' : 'none', speaker_device_id: now ? 'tablet' : null, speaker_name: now ? 'Tablet' : null, ask_before_playing_here: !!now, server_time: 1000 };
    }
    throw new Error(`unexpected ${path}`);
  }) as Api;
}

// the same objects on every render, as the shell hands them
const NO_SONGS: readonly never[] = [];
const NO_RESOLVER = async () => null;

/** Real time, in short steps: React draws what was asked for at the end of each step. */
async function pause(ms: number) {
  for (let waited = 0; waited < ms; waited += 100) await act(async () => { await new Promise((settle) => setTimeout(settle, 100)); });
}

function mount(api: Api, workspaceId: string) {
  let renders = 0;
  const hook = renderHook(() => {
    renders += 1;
    return useLocalFirstPlayer({ api, workspaceId, mix: NO_SONGS, remoteControl: true, resolver: NO_RESOLVER });
  });
  return { hook, renders: () => renders };
}

afterEach(() => setFlags({}));

describe('an idle Cloud page rests (cloud.idle_rest)', () => {
  it('is not drawn again twice a second while nothing plays anywhere', async () => {
    const { hook, renders } = mount(apiWith(() => null), 'ws-idle-rest');
    try {
      await waitFor(() => expect(hook.result.current.device.view).not.toBeNull(), { timeout: 6_000 });
      await pause(300);
      const before = renders();
      await pause(2200);
      // four ticks would have fallen in this stretch; the looks at the session say nothing new
      expect(renders() - before).toBeLessThanOrEqual(1);
    } finally { hook.unmount(); }
  }, 15_000);

  it('follows the clock again as soon as another device plays', async () => {
    let now: SessionState | null = null;
    const { hook, renders } = mount(apiWith(() => now), 'ws-idle-wakes');
    try {
      await waitFor(() => expect(hook.result.current.device.view).not.toBeNull(), { timeout: 6_000 });
      now = session('playing');
      await waitFor(() => expect(hook.result.current.device.view?.session?.state).toBe('playing'), { timeout: 5_000 });
      const before = renders();
      await pause(2200);
      expect(renders() - before).toBeGreaterThanOrEqual(3);
    } finally { hook.unmount(); }
  }, 15_000);

  it('off: the page is drawn again twice a second all the time, as before', async () => {
    setFlags({ [IDLE_REST_FLAG]: false });
    const { hook, renders } = mount(apiWith(() => null), 'ws-idle-off');
    try {
      await waitFor(() => expect(hook.result.current.device.view).not.toBeNull(), { timeout: 6_000 });
      const before = renders();
      await pause(2200);
      expect(renders() - before).toBeGreaterThanOrEqual(3);
    } finally { hook.unmount(); }
  }, 15_000);
});
