import { describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { askForMusicSession, presenceTrack, quietInBackground, silentWav, type TrackElement } from './backgroundPlay';
import type { SessionView } from './playbackWire';

// devices.background_play: the silent track the phone sees beside the mix (its media
// notification, lock-screen controls and Now Playing), the music audio session, and the words
// for a speaker that went quiet in the background.

/** An audio element as a browser runs one: play and pause change `paused` at once, and their
 * events arrive later, as tasks, when the test lets them. */
class FakeTrack implements TrackElement {
  paused = true;
  loop = false;
  src = '';
  preload: '' | 'none' | 'metadata' | 'auto' = '';
  plays = 0;
  pauses = 0;
  refuse: string | null = null;
  private queued: string[] = [];
  private listeners = new Map<string, Set<() => void>>();
  play = vi.fn(async () => {
    if (this.refuse) { const problem = new Error('no'); problem.name = this.refuse; throw problem; }
    this.plays += 1;
    if (this.paused) { this.paused = false; this.queued.push('play'); }
  }) as unknown as HTMLAudioElement['play'];
  pause = vi.fn(() => {
    this.pauses += 1;
    if (!this.paused) { this.paused = true; this.queued.push('pause'); }
  });
  addEventListener = ((type: string, listen: () => void) => {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type)!.add(listen);
  }) as HTMLAudioElement['addEventListener'];
  removeEventListener = ((type: string, listen: () => void) => { this.listeners.get(type)?.delete(listen); }) as HTMLAudioElement['removeEventListener'];
  removeAttribute = vi.fn();
  /** Deliver the events that were queued. */
  flush() {
    const events = this.queued;
    this.queued = [];
    for (const type of events) for (const listen of [...(this.listeners.get(type) ?? [])]) listen();
  }
  /** The system plays or pauses it (a call, another app, the notification). */
  system(kind: 'play' | 'pause') {
    this.paused = kind === 'pause';
    for (const listen of [...(this.listeners.get(kind) ?? [])]) listen();
  }
}

const settle = async () => { for (let turn = 0; turn < 5; turn += 1) await Promise.resolve(); };

const made = () => {
  const element = new FakeTrack();
  const onSystemPause = vi.fn();
  const onSystemPlay = vi.fn();
  const track = presenceTrack({ make: () => element, source: () => 'blob:silence', onSystemPause, onSystemPlay });
  return { element, track, onSystemPause, onSystemPlay };
};

describe('the silent track', () => {
  it('is a looping track of silence, long enough for Chrome to call it media', () => {
    const wav = silentWav(10, 8000);
    const text = (from: number, to: number) => String.fromCharCode(...wav.slice(from, to));
    expect(text(0, 4)).toBe('RIFF');
    expect(text(8, 12)).toBe('WAVE');
    expect(wav.length).toBe(44 + 80_000);
    expect(new DataView(wav.buffer).getUint32(24, true)).toBe(8000);
    // 8-bit audio is unsigned: silence is the middle value
    expect(wav.slice(44).every((sample) => sample === 128)).toBe(true);
  });

  it('plays while the mix plays and stops when it stops', async () => {
    const { element, track } = made();
    track.follow(true);
    await settle();
    element.flush();
    expect(element.paused).toBe(false);
    expect(element.loop).toBe(true);
    expect(element.src).toBe('blob:silence');
    expect(track.playing()).toBe(true);
    track.follow(false);
    await settle();
    element.flush();
    expect(element.paused).toBe(true);
    expect(track.playing()).toBe(false);
  });

  it('never reaches the element for a stop and a start in one go (a skip)', async () => {
    const { element, track } = made();
    track.follow(true);
    await settle();
    element.flush();
    track.follow(false);
    track.follow(true);
    await settle();
    expect(element.pauses).toBe(0);
    expect(element.plays).toBe(1);
  });

  it('pauses the mix when the system pauses the track, and plays it when the system plays it', async () => {
    const { element, track, onSystemPause, onSystemPlay } = made();
    track.follow(true);
    await settle();
    element.flush();
    element.system('pause');
    expect(onSystemPause).toHaveBeenCalledTimes(1);
    track.follow(false);
    await settle();
    element.system('play');
    expect(onSystemPlay).toHaveBeenCalledTimes(1);
  });

  it('never mistakes its own late events for the system', async () => {
    const { element, track, onSystemPause, onSystemPlay } = made();
    track.follow(true);
    await settle();
    track.follow(false);
    await settle();
    // both events arrive only now, after the pause that followed the play
    element.flush();
    expect(onSystemPlay).not.toHaveBeenCalled();
    expect(onSystemPause).not.toHaveBeenCalled();
  });

  it('from a press, plays once and stops again when the mix is not playing yet', async () => {
    const { element, track } = made();
    track.prime();
    expect(element.plays).toBe(1);
    await settle();
    element.flush();
    expect(element.paused).toBe(true);
  });

  it('counts a play the browser refused as never begun', async () => {
    const { element, track, onSystemPlay } = made();
    element.refuse = 'NotAllowedError';
    track.follow(true);
    await settle();
    expect(track.playing()).toBe(false);
    element.refuse = null;
    track.follow(false);
    await settle();
    // the system then plays it (the notification): that is the system's, not a stale own play
    element.system('play');
    expect(onSystemPlay).toHaveBeenCalledTimes(1);
  });

  it('lets go of everything when disposed', async () => {
    const { element, track } = made();
    track.follow(true);
    await settle();
    element.flush();
    track.dispose();
    expect(element.paused).toBe(true);
    expect(element.removeAttribute).toHaveBeenCalledWith('src');
    expect(track.playing()).toBe(false);
  });
});

describe('the music audio session', () => {
  it('asks Safari for playback, so the mix outlives the lock screen and the ringer switch', () => {
    const session = { type: 'auto' };
    expect(askForMusicSession({ audioSession: session } as unknown as Navigator)).toBe(true);
    expect(session.type).toBe('playback');
  });

  it('does nothing where there is no audio session', () => {
    expect(askForMusicSession({} as Navigator)).toBe(false);
    expect(askForMusicSession(undefined)).toBe(false);
  });
});

describe('a speaker that went quiet in the background', () => {
  const view = (over: Partial<SessionView> = {}, background = true): SessionView => ({
    session: { mix_revision_id: null, song_index: 0, offset_ms: 0, anchor_at: null, state: 'playing', active_device_id: 'phone', lease_expires_at: 0, seq: 1, ...(background ? { speaker_background: true } : {}) },
    speaker: 'offline', speaker_device_id: 'phone', speaker_name: 'Phone', ask_before_playing_here: false, server_time: 0, ...over,
  });

  it('is told apart from one that went away', () => {
    expect(quietInBackground(view())).toBe(true);
    expect(quietInBackground(view({}, false))).toBe(false);
    expect(quietInBackground(view({ speaker: 'elsewhere' }))).toBe(false);
  });

  it('reads as offline with the flag off, as before', () => {
    setFlags({ 'devices.background_play': false });
    expect(quietInBackground(view())).toBe(false);
  });
});
