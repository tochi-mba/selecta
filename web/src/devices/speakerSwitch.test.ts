import { describe, expect, it } from 'vitest';
import { canPlayWords, chipWords, hereLabel, lastOpenWords, playOnRows, pressFor, soundOn, speakerNow, type SpeakerNow } from './speakerSwitch';
import type { SessionState, SessionView } from './playbackWire';
import type { Candidate, Situation } from './whereToPlay';

// devices.speaker_picker: where the music plays, the Play on list and what a press on it does.

const NOW = 1_800_000_000;
const session = (state: SessionState['state'] = 'playing'): SessionState => ({
  mix_revision_id: null, song_index: 0, offset_ms: 0, anchor_at: NOW, state, active_device_id: 'laptop', lease_expires_at: NOW + 60, seq: 1,
});
const view = (speaker: SessionView['speaker'], state: SessionState['state'] = 'playing'): SessionView => ({
  session: speaker === 'none' ? null : session(state), speaker, speaker_device_id: speaker === 'none' ? null : 'laptop',
  speaker_name: speaker === 'here' ? 'Safari on iPhone' : 'Tochi’s laptop', ask_before_playing_here: false, server_time: NOW,
});
const facts = (over: Partial<Parameters<typeof speakerNow>[0]>) => ({ view: view('none'), speakingHere: false, starting: false, otherTab: false, carryOn: false, ...over });

const device = (id: string, over: Partial<Candidate> = {}): Candidate => ({ device_id: id, name: id, last_seen_at: NOW, online: true, songs: 0, reported_at: null, ...over });
const MIX = [1, 2, 3, 4];
const situation = (over: Partial<Situation> = {}): Situation => ({
  thisDeviceId: 'phone', defaultId: null, speaker: null, mixIds: MIX,
  devices: [
    device('phone', { name: 'Safari on iPhone' }),
    device('laptop', { name: 'Tochi’s laptop', songs: 900, reported_at: NOW }),
    device('desk', { name: 'Studio desktop', songs: 40, reported_at: NOW }),
    device('kitchen', { name: 'Kitchen tablet', songs: 10, reported_at: NOW, online: false, last_seen_at: NOW - 3 * 3600 }),
    device('old', { name: 'Old laptop', songs: 10, reported_at: NOW, online: false, last_seen_at: NOW - 40 * 86_400 }),
  ],
  ids: new Map([['laptop', new Set(MIX)], ['desk', new Set([1, 2])], ['kitchen', new Set(MIX)]]),
  ...over,
});
const rows = (now: SpeakerNow, over: Partial<Parameters<typeof playOnRows>[0]> = {}) =>
  playOnRows({ now, situation: situation(), thisDeviceId: 'phone', here: 'This phone', playableHere: false, musicHere: true, serverNow: NOW, ...over });

describe('where the music is, from this tab', () => {
  it('this tab making the sound comes first: a line about another tab can never stand over it', () => {
    // staging, 2026-11-30: "Carry on here" stayed while this very tab played
    expect(speakerNow(facts({ view: view('here'), speakingHere: true, carryOn: true, otherTab: true }))).toEqual({ kind: 'here', paused: false });
    expect(speakerNow(facts({ view: view('here', 'paused'), speakingHere: true }))).toEqual({ kind: 'here', paused: true });
  });

  it('this browser is the speaker but another tab plays, or that tab closed', () => {
    expect(speakerNow(facts({ view: view('here'), otherTab: true }))).toEqual({ kind: 'other_tab' });
    expect(speakerNow(facts({ view: view('here'), carryOn: true, otherTab: true }))).toEqual({ kind: 'carry_on' });
    expect(speakerNow(facts({ view: view('here'), carryOn: true, carryOnStopped: true }))).toEqual({ kind: 'carry_on', stopped: true });
  });

  it('another device plays, is paused, or stopped answering; nothing plays; not known yet', () => {
    expect(speakerNow(facts({ view: view('elsewhere') }))).toEqual({ kind: 'elsewhere', deviceId: 'laptop', name: 'Tochi’s laptop', paused: false });
    expect(speakerNow(facts({ view: view('elsewhere', 'paused') }))).toMatchObject({ kind: 'elsewhere', paused: true });
    expect(speakerNow(facts({ view: view('offline') }))).toEqual({ kind: 'offline', deviceId: 'laptop', name: 'Tochi’s laptop' });
    expect(speakerNow(facts({ view: view('elsewhere', 'stopped') }))).toEqual({ kind: 'none' });
    expect(speakerNow(facts({ view: view('none') }))).toEqual({ kind: 'none' });
    expect(speakerNow(facts({ view: null }))).toEqual({ kind: 'connecting' });
    expect(speakerNow(facts({ view: view('elsewhere'), starting: true }))).toEqual({ kind: 'starting_here' });
  });

  it('says it in plain words, and is quiet until it knows', () => {
    expect(chipWords({ kind: 'here', paused: false }, 'This phone')).toMatchObject({ label: 'This phone', sentence: 'Playing on this phone', tone: 'here' });
    expect(chipWords({ kind: 'elsewhere', deviceId: 'laptop', name: 'Tochi’s laptop', paused: true }, 'This phone')?.sentence).toBe('Paused on Tochi’s laptop');
    expect(chipWords({ kind: 'offline', deviceId: 'laptop', name: 'Tochi’s laptop' }, 'This phone')).toMatchObject({ sentence: 'Tochi’s laptop isn’t answering', tone: 'attention' });
    expect(chipWords({ kind: 'other_tab' }, 'This phone')?.sentence).toBe('Playing in another tab of this browser');
    expect(chipWords({ kind: 'carry_on' }, 'This phone')?.sentence).toBe('The tab that was playing closed. Carry on here');
    // T-20261125-13c6: the other tab only stopped
    expect(chipWords({ kind: 'carry_on', stopped: true }, 'This phone')?.sentence).toBe('The other tab stopped playing. Carry on here');
    expect(chipWords({ kind: 'none' }, 'This phone')?.sentence).toBe('Nothing is playing');
    expect(chipWords({ kind: 'connecting' }, 'This phone')).toBeNull();
    expect(chipWords({ kind: 'here', paused: false }, 'This phone', 'Tochi’s laptop')?.sentence).toBe('Moving the music to Tochi’s laptop…');
    expect(hereLabel('phone')).toBe('This phone');
    expect(hereLabel('laptop')).toBe('This computer');
    expect(hereLabel('tv')).toBe('This TV');
  });
});

describe('the Play on list', () => {
  it('this device first, then the one playing, then the ones that can play by how much, then the rest with their reason', () => {
    const list = rows({ kind: 'elsewhere', deviceId: 'laptop', name: 'Tochi’s laptop', paused: false });
    expect(list.rows.map((row) => row.deviceId)).toEqual(['phone', 'laptop', 'desk']);
    const [phone, laptop, desk] = list.rows;
    expect(phone).toMatchObject({ name: 'This phone', subname: 'Safari on iPhone', here: true, action: null, detail: 'Has no music connected' });
    expect(laptop).toMatchObject({ current: true, detail: 'Playing now', action: null });
    expect(desk).toMatchObject({ action: 'Move there', detail: 'Plays 2 of 4 songs. 2 will be skipped' });
    // not open: named once, out of the way, with when; a device away a month is left to Devices
    expect(list.away).toEqual([expect.objectContaining({ deviceId: 'kitchen', detail: 'Last open 3 hours ago', action: null })]);
  });

  it('a device with none of these songs cannot be chosen, and says why', () => {
    const list = rows({ kind: 'none' }, { situation: situation({ ids: new Map([['laptop', new Set(MIX)], ['desk', new Set([9])]]) }) });
    expect(list.rows.find((row) => row.deviceId === 'desk')).toMatchObject({ action: null, detail: 'Has none of these songs' });
    expect(list.rows.find((row) => row.deviceId === 'laptop')).toMatchObject({ action: 'Play there', detail: 'Plays all 4 songs' });
  });

  it('with the cloud library, a phone with no music of its own plays the songs kept there', () => {
    const cloud = { ids: new Set([1, 2, 3]), songs: 3 };
    const list = rows({ kind: 'elsewhere', deviceId: 'laptop', name: 'Tochi’s laptop', paused: false }, { situation: situation({ cloud }), playableHere: true });
    expect(list.rows[0]).toMatchObject({ here: true, action: 'Play here', detail: 'Plays 3 of 4 songs from your cloud library. 1 will be skipped' });
  });

  it('this device when another tab of it plays, or that tab closed: carry on in this tab', () => {
    expect(rows({ kind: 'other_tab' }).rows[0]).toMatchObject({ current: true, action: 'Play in this tab', detail: 'Playing in another tab of this browser' });
    expect(rows({ kind: 'carry_on' }).rows[0]).toMatchObject({ action: 'Carry on here', attention: true });
    expect(rows({ kind: 'here', paused: false }).rows[0]).toMatchObject({ current: true, action: null, detail: 'Playing now' });
  });

  it('a speaker that stopped answering keeps its place in the list, and the others carry on from it', () => {
    const list = rows({ kind: 'offline', deviceId: 'laptop', name: 'Tochi’s laptop' }, { playableHere: true });
    expect(list.rows[1]).toMatchObject({ deviceId: 'laptop', current: true, online: false, attention: true, action: null });
    expect(list.rows[0].action).toBe('Play here');
  });

  it('nothing to play here: says so rather than offering a Play that cannot work', () => {
    expect(rows({ kind: 'none' }, { musicHere: false, playableHere: true }).rows[0]).toMatchObject({ action: null, detail: 'No mix to play here yet' });
    expect(rows({ kind: 'none' }, { musicHere: false, mixAnywhere: false }).rows.find((row) => row.deviceId === 'laptop')).toMatchObject({ action: null, detail: 'No mix to play yet' });
  });

  it('before the devices are read, this device is still listed', () => {
    expect(rows({ kind: 'none' }, { situation: null, playableHere: true })).toEqual({ rows: [expect.objectContaining({ deviceId: 'phone', action: 'Play here', detail: 'Can play this mix' })], away: [] });
  });

  it('words for how much a device can play', () => {
    expect(canPlayWords(4, 4)).toBe('Plays all 4 songs');
    expect(canPlayWords(1, 4, true)).toBe('Plays 1 of 4 songs from your cloud library. 3 will be skipped');
    expect(canPlayWords(null, 4)).toBe('Has music connected');
    expect(lastOpenWords(60)).toBe('Last open 1 minute ago');
    expect(lastOpenWords(3 * 86_400)).toBe('Last open 3 days ago');
  });
});

describe('what a press does', () => {
  const elsewhere: SpeakerNow = { kind: 'elsewhere', deviceId: 'laptop', name: 'Tochi’s laptop', paused: false };
  const row = (over: Partial<Parameters<typeof pressFor>[0]>) => ({ deviceId: 'desk', name: 'Studio desktop', subname: null, here: false, current: false, online: true, detail: '', action: 'Move there', ...over });

  it('moves music under way from where it is, and starts it when nothing plays', () => {
    expect(pressFor(row({}), elsewhere)).toEqual({ kind: 'move_to', deviceId: 'desk', name: 'Studio desktop' });
    expect(pressFor(row({}), { kind: 'none' })).toEqual({ kind: 'start_on', deviceId: 'desk', name: 'Studio desktop' });
    expect(pressFor(row({ deviceId: 'phone', here: true }), elsewhere)).toEqual({ kind: 'move_here' });
    expect(pressFor(row({ deviceId: 'phone', here: true }), { kind: 'none' })).toEqual({ kind: 'start_here' });
    expect(pressFor(row({ deviceId: 'phone', here: true }), { kind: 'other_tab' })).toEqual({ kind: 'this_tab' });
    expect(pressFor(row({ deviceId: 'phone', here: true }), { kind: 'carry_on' })).toEqual({ kind: 'this_tab' });
  });

  it('a row that cannot be pressed does nothing', () => {
    expect(pressFor(row({ action: null }), elsewhere)).toBeNull();
  });

  it('knows which device the music landed on', () => {
    expect(soundOn({ kind: 'here', paused: false }, 'phone')).toBe('phone');
    expect(soundOn(elsewhere, 'phone')).toBe('laptop');
    expect(soundOn({ kind: 'offline', deviceId: 'laptop', name: 'x' }, 'phone')).toBeNull();
    expect(soundOn({ kind: 'other_tab' }, 'phone')).toBeNull();
  });
});
