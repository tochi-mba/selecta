import { describe, expect, it } from 'vitest';
import { setFlags } from '../flags';
import { unansweredWords } from './pressConfirm';
import { stateWords, whereWords, type RemoteSession } from './remoteNow';
import { chipWords, playOnRows, speakerNow } from './speakerSwitch';
import type { SessionView } from './playbackWire';

// devices.background_play: what a remote says about a speaker that went quiet after its page went
// to the background (a locked phone, another app in front): in the background, with the fix on
// that device, never just "offline".

const session = (background: boolean): RemoteSession => ({
  mix_revision_id: null, song_index: 0, offset_ms: 0, anchor_at: null, state: 'playing', active_device_id: 'phone',
  lease_expires_at: 0, seq: 1, programme: [{ song_id: 1, sha256: 'a' }], ...(background ? { speaker_background: true } : {}),
});
const view = (background: boolean): SessionView => ({
  session: session(background), speaker: 'offline', speaker_device_id: 'phone', speaker_name: 'Phone',
  ask_before_playing_here: false, server_time: 0,
});

describe('a speaker that went quiet in the background', () => {
  it('is in the background, with the fix on that device', () => {
    expect(whereWords(view(true))).toBe('Phone is in the background');
    expect(stateWords(view(true), session(true))).toContain('Open SelectaDJ on Phone');
  });

  it('is offline as before when it never said so, or with the flag off', () => {
    expect(whereWords(view(false))).toBe('Phone is offline');
    setFlags({ 'devices.background_play': false });
    expect(whereWords(view(true))).toBe('Phone is offline');
  });

  it('says so in the control and the Play on list', () => {
    const now = speakerNow({ view: view(true), speakingHere: false, starting: false, otherTab: false, carryOn: false });
    expect(now).toEqual({ kind: 'offline', deviceId: 'phone', name: 'Phone', background: true });
    expect(chipWords(now, 'This computer')?.sentence).toBe('Phone is in the background');
    const { rows } = playOnRows({ now, situation: null, thisDeviceId: 'laptop', here: 'This computer', playableHere: true, musicHere: true, serverNow: 0 });
    expect(rows.find((row) => row.deviceId === 'phone')?.detail).toMatch(/^In the background/);
  });

  it('keeps the old words for a speaker that never said it was in the background', () => {
    const now = speakerNow({ view: view(false), speakingHere: false, starting: false, otherTab: false, carryOn: false });
    expect(now).toEqual({ kind: 'offline', deviceId: 'phone', name: 'Phone' });
    expect(chipWords(now, 'This computer')?.sentence).toBe('Phone isn’t answering');
  });

  it('names the likely reason when a press got no answer', () => {
    expect(unansweredWords('Phone', true)).toBe("Phone didn't answer: SelectaDJ is in the background there. Open it on Phone to carry on.");
    expect(unansweredWords('Phone')).toBe("Phone didn't answer. Nothing changed there.");
  });
});
