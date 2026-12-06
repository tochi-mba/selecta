import { countOf } from '../ui/format';
import type { DeviceKind } from './deviceInfo';
import type { SessionView } from './playbackWire';
import { quietInBackground } from './backgroundPlay';
import { pickerOrder, whyNot, type Candidate, type Situation } from './whereToPlay';

// devices.speaker_picker: where the music plays, said in one place, and the list that moves it.
//
// Every device signed in to the account can make the sound; one does at a time (ADR-0415). This
// module answers, from what the playback hook already knows, three things and nothing else:
// - which device makes the sound now, as the person would say it ("Playing on Tochi's phone"),
//   with this tab's own state first, so a line about another tab can never outlive this tab
//   playing (staging, 2026-11-30: "Carry on here" stayed up while that same tab played);
// - every device as a row of the Play on list: the one playing, the ones that can play this mix
//   (and how much of it), the ones that can't and why, and the ones not open right now;
// - what a press on a row does: move the music there from where it is, or start it there.
// Everything here is pure, so each state has a unit test (speakerSwitch.test.ts).

/** Where the music is, from this tab's point of view. */
export type SpeakerNow =
  | { kind: 'connecting' }
  /** this tab makes the sound (or holds it, paused) */
  | { kind: 'here'; paused: boolean }
  /** this tab was pressed to take the sound and is starting */
  | { kind: 'starting_here' }
  /** this browser is the speaker, and another of its tabs makes the sound */
  | { kind: 'other_tab' }
  /** the tab that made the sound closed (or, `stopped`, only stopped playing); this one carries
   * on with a press */
  | { kind: 'carry_on'; stopped?: true }
  | { kind: 'elsewhere'; deviceId: string; name: string; paused: boolean }
  /** the speaker stopped checking in; its last place is kept. `background` (devices.background_play):
   * it said SelectaDJ went to the background there before it went quiet */
  | { kind: 'offline'; deviceId: string; name: string; background?: true }
  | { kind: 'none' };

export type SpeakerFacts = {
  view: SessionView | null;
  /** this tab makes the sound now (usePlaybackDevice's isSpeaker) */
  speakingHere: boolean;
  starting: boolean;
  otherTab: boolean;
  carryOn: boolean;
  /** T-20261125-13c6: the tab that played only stopped, rather than closing */
  carryOnStopped?: boolean;
};

/** The line for a tab that carries on where another left off: it closed, or only stopped. */
export const carriedWords = (stopped: boolean | undefined): string => (stopped ? 'The other tab stopped playing' : 'The tab that was playing closed');

export function speakerNow({ view, speakingHere, starting, otherTab, carryOn, carryOnStopped }: SpeakerFacts): SpeakerNow {
  // this tab's own sound comes first: nothing said about another tab can stand over it
  if (speakingHere) return { kind: 'here', paused: view?.session?.state === 'paused' };
  if (starting) return { kind: 'starting_here' };
  if (!view) return { kind: 'connecting' };
  const session = view.session;
  const live = !!session && session.state !== 'stopped';
  if (view.speaker === 'here' && live) {
    if (carryOn) return carryOnStopped ? { kind: 'carry_on', stopped: true } : { kind: 'carry_on' };
    if (otherTab) return { kind: 'other_tab' };
    // this device's lease, no sound in this tab yet (a reload paused it): Play carries on here
    return { kind: 'here', paused: true };
  }
  const name = view.speaker_name ?? 'another device';
  if (view.speaker === 'offline' && session && view.speaker_device_id) return { kind: 'offline', deviceId: view.speaker_device_id, name, ...(quietInBackground(view) ? { background: true as const } : {}) };
  if (view.speaker === 'elsewhere' && live && view.speaker_device_id) return { kind: 'elsewhere', deviceId: view.speaker_device_id, name, paused: session.state === 'paused' };
  return { kind: 'none' };
}

/** Whether there is music under way (playing, paused or kept from a speaker that went away): a
 * press on a device then moves it, from where it is; with none, the press starts the mix there. */
export const musicUnderWay = (now: SpeakerNow): boolean => now.kind !== 'none' && now.kind !== 'connecting';

/** The device in hand, said the way a person says it. */
export function hereLabel(kind: DeviceKind): string {
  switch (kind) {
    case 'phone': return 'This phone';
    case 'tablet': return 'This tablet';
    case 'laptop': return 'This computer';
    case 'tv': return 'This TV';
    default: return 'This computer';
  }
}

/** The control's words. `label` is the short face (the mini player); `lead` + `name` + `tail` is the
 * line on Listen; `sentence` is what a screen reader hears before "Choose where the music plays". */
export type ChipWords = { label: string; lead: string; name: string; tail: string; sentence: string; tone: 'here' | 'elsewhere' | 'attention' | 'quiet' };

export function chipWords(now: SpeakerNow, here: string, moving: string | null = null): ChipWords | null {
  const lower = here.charAt(0).toLowerCase() + here.slice(1);
  const words = (label: string, lead: string, name: string, tail: string, tone: ChipWords['tone']): ChipWords => ({ label, lead, name, tail, sentence: `${lead}${name}${tail}`, tone });
  if (moving) return words(moving, 'Moving the music to ', moving, '…', 'elsewhere');
  switch (now.kind) {
    case 'connecting': return null;
    case 'here': return words(here, now.paused ? 'Paused on ' : 'Playing on ', lower, '', 'here');
    case 'starting_here': return words(here, 'Starting on ', lower, '…', 'here');
    case 'other_tab': return words('Another tab', 'Playing in ', 'another tab', ' of this browser', 'quiet');
    case 'carry_on': return words('Carry on here', '', carriedWords(now.stopped), '. Carry on here', 'attention');
    case 'elsewhere': return words(now.name, now.paused ? 'Paused on ' : 'Playing on ', now.name, '', 'elsewhere');
    case 'offline': return words(now.name, '', now.name, now.background ? ' is in the background' : ' isn’t answering', 'attention');
    default: return words('Play on', '', 'Nothing is playing', '', 'quiet');
  }
}

/** What a device can play of the music in question, said before the press. */
export function canPlayWords(held: number | null, total: number, cloudOnly = false): string {
  const from = cloudOnly ? ' from your cloud library' : '';
  if (held === null || total <= 0) return cloudOnly ? 'Plays your cloud library' : 'Has music connected';
  if (held >= total) return `Plays all ${countOf(total, 'song')}${from}`;
  const left = total - held;
  return `Plays ${held} of ${countOf(total, 'song')}${from}. ${left} will be skipped`;
}

const FORGOTTEN_AFTER_S = 30 * 86_400;
/** "Last open 3 hours ago", for a device that isn't open. */
export function lastOpenWords(seconds: number): string {
  const minutes = Math.max(1, Math.round(seconds / 60));
  if (minutes < 90) return `Last open ${minutes} ${minutes === 1 ? 'minute' : 'minutes'} ago`;
  const hours = Math.round(minutes / 60);
  return hours < 36 ? `Last open ${hours} hours ago` : `Last open ${Math.round(hours / 24)} days ago`;
}

/** One device in the Play on list. `action` is the row's button words; null when it can't be
 * pressed (it is the one playing, or it can't play this, and `detail` says why). */
export type PlayOnRow = {
  deviceId: string;
  name: string;
  /** the device's own name, under "This phone" */
  subname: string | null;
  here: boolean;
  current: boolean;
  online: boolean;
  detail: string;
  action: string | null;
  attention?: boolean;
  /** what sort of device it is, when the holdings say (T-20261130-d2d9) */
  kind?: DeviceKind;
};

export type RowsInput = {
  now: SpeakerNow;
  /** the devices and what they hold; null until the holdings are read */
  situation: Situation | null;
  thisDeviceId: string | null;
  here: string;
  /** this device can play the music in question by its own count (its own songs, ahead of the
   * server's report) or from the cloud library */
  playableHere: boolean;
  /** songs of it this device holds itself, by its own count; 0 when none or not known */
  hereSongs?: number;
  /** there is a mix or a programme this device could play */
  musicHere: boolean;
  /** there is a mix another device could be asked to start (this one's, or the account's newest);
   * the same as `musicHere` when not given */
  mixAnywhere?: boolean;
  /** the server's clock, in seconds */
  serverNow: number;
};

export type PlayOnList = { rows: PlayOnRow[]; away: PlayOnRow[] };

/** whereToPlay's reason as a row's line: the row already names the device, and its lines carry
 * no full stop */
const stripName = (why: string, name: string) => (why.startsWith(name) ? why.slice(name.length).trim().replace(/^./, (first) => first.toUpperCase()) : why).replace(/\.$/, '');

export function playOnRows({ now, situation, thisDeviceId, here, playableHere, hereSongs = 0, musicHere, mixAnywhere = musicHere, serverNow }: RowsInput): PlayOnList {
  const devices: readonly Candidate[] = situation?.devices ?? [];
  const total = situation?.mixIds.length ?? 0;
  const options = situation ? pickerOrder(situation) : [];
  const optionOf = (id: string) => options.find((option) => option.device.device_id === id) ?? null;
  const underWay = musicUnderWay(now);
  const speakerId = now.kind === 'elsewhere' || now.kind === 'offline' ? now.deviceId : null;

  // this device: always first, by the words a person uses for the one in their hand
  const mine = devices.find((device) => device.device_id === thisDeviceId) ?? null;
  const hereRow = ((): PlayOnRow | null => {
    if (!thisDeviceId) return null;
    const base = { deviceId: thisDeviceId, name: here, subname: mine && mine.name !== here ? mine.name : null, here: true, online: true };
    if (now.kind === 'here') return { ...base, current: true, detail: now.paused ? 'Paused here' : 'Playing now', action: null };
    if (now.kind === 'starting_here') return { ...base, current: true, detail: 'Starting here…', action: null };
    if (now.kind === 'other_tab') return { ...base, current: true, detail: 'Playing in another tab of this browser', action: 'Play in this tab' };
    if (now.kind === 'carry_on') return { ...base, current: true, detail: carriedWords(now.stopped), action: 'Carry on here', attention: true };
    if (!musicHere) return { ...base, current: false, detail: 'No mix to play here yet', action: null };
    const option = optionOf(thisDeviceId);
    // its own count first: the server's report of what it holds can lag an import
    const held = hereSongs > 0 ? Math.max(hereSongs, option?.held ?? 0) : option?.held ?? null;
    if (!playableHere && !option?.usable) {
      const why = mine && situation ? whyNot({ ...mine, online: true }, situation) : null;
      return { ...base, current: false, detail: why ? stripName(why, mine!.name) : 'Has none of these songs', action: null };
    }
    const detail = total && held ? canPlayWords(held, total, !!option?.cloud && hereSongs === 0) : 'Can play this mix';
    return { ...base, current: false, detail, action: 'Play here' };
  })();

  const rows: PlayOnRow[] = hereRow ? [hereRow] : [];
  const away: PlayOnRow[] = [];
  const others = devices.filter((device) => device.device_id !== thisDeviceId);
  // the one playing, next: where the music is now
  const speaker = speakerId ? others.find((device) => device.device_id === speakerId) ?? null : null;
  if (speakerId && now.kind !== 'connecting') {
    const name = speaker?.name ?? (now.kind === 'elsewhere' || now.kind === 'offline' ? now.name : 'Another device');
    const kindOf = speaker?.kind ? { kind: speaker.kind } : {};
    rows.push(now.kind === 'offline'
      ? { ...kindOf, deviceId: speakerId, name, subname: null, here: false, current: true, online: false, detail: now.kind === 'offline' && now.background ? 'In the background and not answering. Open SelectaDJ there, or carry on from its last place on another device' : 'Isn’t answering. Its last place is kept, so another device can carry on from there', action: null, attention: true }
      : { ...kindOf, deviceId: speakerId, name, subname: null, here: false, current: true, online: true, detail: now.kind === 'elsewhere' && now.paused ? 'Paused' : 'Playing now', action: null });
  }
  // the rest that are open, the ones that can play first (by how much of it they hold), then the
  // ones that can't, each with its reason; devices not open are named once, out of the way
  const open = others.filter((device) => device.device_id !== speakerId && device.online);
  const ranked = [...open].sort((one, other) => {
    const a = options.findIndex((option) => option.device.device_id === one.device_id);
    const b = options.findIndex((option) => option.device.device_id === other.device_id);
    return (a < 0 ? options.length : a) - (b < 0 ? options.length : b) || other.last_seen_at - one.last_seen_at;
  });
  const able: PlayOnRow[] = [];
  const unable: PlayOnRow[] = [];
  for (const device of ranked) {
    const option = optionOf(device.device_id);
    const why = situation ? whyNot(device, situation) : null;
    const base = { ...(device.kind ? { kind: device.kind } : {}), deviceId: device.device_id, name: device.name, subname: null, here: false, current: false, online: true };
    if (!mixAnywhere && !underWay) unable.push({ ...base, detail: 'No mix to play yet', action: null });
    else if (option?.usable && !why) able.push({ ...base, detail: total ? canPlayWords(option.held, total, !!option.cloud) : 'Has music connected', action: underWay ? 'Move there' : 'Play there' });
    else unable.push({ ...base, detail: why ? stripName(why, device.name) : 'Has no music connected', action: null });
  }
  rows.push(...able, ...unable);
  for (const device of others) {
    if (device.online || device.device_id === speakerId) continue;
    const seconds = serverNow - device.last_seen_at;
    if (seconds > FORGOTTEN_AFTER_S) continue;
    away.push({ ...(device.kind ? { kind: device.kind } : {}), deviceId: device.device_id, name: device.name, subname: null, here: false, current: false, online: false, detail: lastOpenWords(seconds), action: null });
  }
  return { rows, away };
}

/** What a row's press does: carry on in this tab, move the music under way, or start it. */
export type Press = { kind: 'this_tab' } | { kind: 'move_here' } | { kind: 'start_here' } | { kind: 'move_to'; deviceId: string; name: string } | { kind: 'start_on'; deviceId: string; name: string } | null;

export function pressFor(row: PlayOnRow, now: SpeakerNow): Press {
  if (!row.action) return null;
  if (row.here) {
    if (now.kind === 'other_tab' || now.kind === 'carry_on') return { kind: 'this_tab' };
    return musicUnderWay(now) ? { kind: 'move_here' } : { kind: 'start_here' };
  }
  return musicUnderWay(now) ? { kind: 'move_to', deviceId: row.deviceId, name: row.name } : { kind: 'start_on', deviceId: row.deviceId, name: row.name };
}

/** The device the session names as making the sound, as this tab knows it; null with none. */
export function soundOn(now: SpeakerNow, thisDeviceId: string | null): string | null {
  if (now.kind === 'here') return thisDeviceId;
  if (now.kind === 'elsewhere') return now.deviceId;
  return null;
}

/** Said once the music really is where it was sent. */
export const movedWords = (to: string): string => `Now playing on ${to}. It carried on from the same place.`;
export const startedWords = (to: string): string => `Now playing on ${to}.`;
