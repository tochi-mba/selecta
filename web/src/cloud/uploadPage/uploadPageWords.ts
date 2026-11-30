import { countOf } from '../../ui/format';
import type { StatusKind } from '../../ui/controls';
import { minutes } from '../hosted/hostedWords';
import type { RunSnapshot, Tally, UploadItem } from './uploadRunState';

// Upload music in plain words (`cloud.upload_page`). Songs are kept "in your cloud library"; the
// space they take is "Cloud storage". The words a member never reads: part, session, object,
// asset, hosted.

/** Decimal sizes as the rest of Cloud writes them, down to a small file: "640 KB", "8.4 MB", "1.2 GB". */
export function sizeWords(bytes: number): string {
  if (bytes >= 1_000_000_000) return `${(bytes / 1_000_000_000).toFixed(1)} GB`;
  if (bytes >= 1_000_000) return `${(bytes / 1_000_000).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1000))} KB`;
}

export const songs = (count: number) => countOf(count, 'song');

/** How far one song has got, as a whole number of percent that never reads 100 before it is done. */
export function percentOf(item: Pick<UploadItem, 'sent' | 'size'>): number {
  if (item.size <= 0) return 0;
  return Math.min(99, Math.floor((item.sent / item.size) * 100));
}

// Why a song did not go. Each is a whole sentence, and says what to do where there is something.
export const NO_ROOM = 'There is not enough Cloud storage left for this song.';
export const CONNECTION_LOST = 'The connection dropped before this finished. Try again and it carries on from where it stopped.';
export const NOT_READABLE = 'SelectaDJ could not read this file. If it has moved or changed, choose it again.';
export const NOT_STARTED = 'SelectaDJ could not start this upload. Try again in a moment.';
export const NOT_AUDIO = 'SelectaDJ could not read this as music, so it was not added.';
export const NOT_FINISHED = 'This did not finish. Try again and it carries on from where it stopped.';
export const CHECK_FAILED = 'SelectaDJ could not finish checking this song. Try again to upload it once more.';
export const SAME_IN_LIST = 'The same as another song in this list.';
export const SERVICE_DOWN = 'SelectaDJ is not answering right now. Your songs are still listed here. Carry on in a moment.';
export const DECLINED = 'Nothing was uploaded, because the upload statement was not confirmed.';
export const RIGHTS_FIRST = 'Agree to the upload statement, then start again.';
export const MOVED = 'SelectaDJ could not find this file. If it moved or was renamed, choose it again.';
export const NO_ROOM_REST = 'Your Cloud storage is full, so the rest are waiting. Make room or get more storage, then carry on.';
export const MOVED_TAB = 'This upload moved to another SelectaDJ tab.';
export const ELSEWHERE_ADD = 'Your upload list is open in another SelectaDJ tab. Use this tab instead to add songs here.';
export const RAN_OUT_OF_TIME = 'This upload ran out of time before it could be kept. Try again and SelectaDJ sends it afresh.';
/** For an answer too technical to show as it is. */
export const NOT_KEPT = 'SelectaDJ could not finish keeping this song. Try again in a moment.';

/** Words that belong to the service's insides, never to a member: an id, a reservation, a session,
 * an exception's name, a status code. */
const TECHNICAL = /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\b[0-9A-HJKMNP-TV-Z]{26}\b|reservation|upload session|traceback|exception|sqlalchemy|\bnull\b|\bundefined\b|\bHTTP \d{3}\b|\b(?:4|5)\d\d\b(?= error)/i;
const EXPIRED = /expired|ran out of time|took too long/i;
/** A browser's own words for a request that never got an answer. */
const NETWORK = /failed to fetch|networkerror|load failed|request failed \(|network request failed/i;

/** What a song's trouble says on the page: the service's own words when they are plain, else ours.
 * Every detail an upload shows passes through here, so an id or a reservation never reaches it. */
export function memberWords(detail: string | undefined): string | undefined {
  if (!detail) return detail;
  const words = detail.trim();
  if (NETWORK.test(words)) return CONNECTION_LOST;
  if (!TECHNICAL.test(words)) return words;
  return EXPIRED.test(words) ? RAN_OUT_OF_TIME : NOT_KEPT;
}

// --- leaving the tab (`cloud.upload_keeps_going`) ---

/** What a running upload says about leaving the tab, for the browser it runs in. */
export function awayWords(how: { phone: boolean; keepsFiles: boolean }): string {
  if (how.phone) return 'Keep SelectaDJ open on this screen. Your phone pauses uploads while you use other apps, and they carry on when you come back.';
  if (how.keepsFiles) return 'You can use other tabs and apps. If this tab closes, SelectaDJ carries on from where it stopped when you open it again.';
  return 'You can use other tabs and apps. If this tab closes, choose the same songs again and each one carries on from where it stopped.';
}

/** "today at 21:14", "yesterday at 09:02", "on 27 Nov". */
export function whenWords(at: number, now = Date.now()): string {
  const then = new Date(at);
  const time = then.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  const day = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const days = Math.round((day(new Date(now)) - day(then)) / 86_400_000);
  if (days <= 0) return `today at ${time}`;
  if (days === 1) return `yesterday at ${time}`;
  return `on ${then.toLocaleDateString([], { day: 'numeric', month: 'short' })}`;
}

/** A list kept from an earlier visit: its headline and what to do. `folders`: a folder can be chosen. */
export function keptWords(tally: Tally, savedAt: number, folders: boolean): { title: string; lead: string } {
  const left = tally.waiting + tally.stopped;
  const title = `${songs(left)} still to upload`;
  const done = tally.added ? `${tally.added.toLocaleString()} of ${songs(tally.total)} are in your cloud library. ` : '';
  const stopped = `Uploading stopped when SelectaDJ closed ${whenWords(savedAt)}. What was sent is kept, so nothing starts again.`;
  if (tally.away > tally.awayAsk) {
    const choose = tally.away - tally.awayAsk;
    return { title, lead: `${done}${stopped} Choose the same ${choose === 1 ? 'song' : 'songs'}${folders ? ' or folder' : ''} again and SelectaDJ finds ${choose === 1 ? 'it' : 'each one'} in this list.` };
  }
  return { title, lead: `${done}${stopped}` };
}

// --- carrying on after a reload (`cloud.upload_resume`) ---

/** How many songs one press of Carry on uploading sends on: while the list is going, the ones
 * waiting for the browser's OK; otherwise every song that can go, those included. */
export function carryOnCount(run: Pick<RunSnapshot, 'running' | 'tally'>): number {
  const { tally } = run;
  return run.running ? tally.awayAsk : tally.waiting + tally.stopped - (tally.away - tally.awayAsk);
}

export const carryOnLabel = (count: number) => `Carry on uploading ${songs(count)}`;

/** The card at the top of Upload music while kept songs wait for the browser's OK. */
export function carryOnWords(asking: boolean, notAllowed: boolean): { title: string; lead: string } {
  const title = 'Your uploads can carry on';
  if (asking) return { title, lead: 'Your browser is asking whether SelectaDJ may read these songs again. Allow it to carry on.' };
  if (notAllowed) return { title, lead: 'Your browser did not allow it. Press Carry on again and choose Allow, or choose the same songs again.' };
  return { title, lead: 'Your browser asks before SelectaDJ reads your songs again. One press asks once for all of them.' };
}

/** The songs a reload would ask for again, where the device has no room to keep a copy of each. */
export function reloadWords(count: number): { title: string; lead: string } {
  return {
    title: `If this page reloads, ${count === 1 ? '1 song needs' : `${count.toLocaleString()} songs need`} choosing again`,
    lead: 'This device has room for a copy of the next songs only, and SelectaDJ keeps more as these finish. A song with a copy carries on by itself after a reload.',
  };
}

/** What choosing songs again found in a kept list. */
export function foundWords(found: number, left: number): string {
  const back = found === 1 ? 'Found 1 song of this list. It carries on from where it stopped.' : `Found ${found.toLocaleString()} songs of this list. They carry on from where they stopped.`;
  const rest = left ? ` ${left === 1 ? '1 still needs' : `${left.toLocaleString()} still need`} choosing.` : '';
  return `${back}${rest}`;
}

/** Another tab of this browser has the list. */
export function elsewhereWords(state: { running: boolean; total: number; settled: number }): { title: string; lead: string } {
  if (state.running) {
    return { title: 'Uploading in another tab', lead: `${state.settled.toLocaleString()} of ${songs(state.total)} done there. Keep that tab open while it uploads, or move the upload here.` };
  }
  return { title: 'Your upload list is open in another tab', lead: 'SelectaDJ uploads from one tab at a time. Move the list here to see it and add songs.' };
}

/** Bytes have not moved for a while, though the run is going. */
export function stallWords(items: readonly UploadItem[]): string {
  const moving = items.filter((item) => item.state === 'uploading' || item.state === 'finishing' || item.state === 'verifying');
  if (moving.length && moving.every((item) => item.state === 'finishing')) return 'SelectaDJ is checking the songs just sent. The rest carry on when it has.';
  if (moving.length && moving.every((item) => item.state === 'verifying')) return 'Every song is sent. SelectaDJ is checking the last ones.';
  return 'Nothing has moved for a few seconds. SelectaDJ keeps trying by itself.';
}

/** One song's state: the mark it carries (ui/controls Status) and its words. */
export function stateOf(item: UploadItem): { kind: StatusKind; words: string } {
  switch (item.state) {
    case 'waiting': return item.away === 'choose' ? { kind: 'paused', words: 'Choose it again' } : { kind: 'queued', words: 'Waiting' };
    case 'checking': return { kind: 'working', words: 'Getting ready' };
    case 'uploading': return { kind: 'working', words: `${item.resumed ? 'Carrying on' : 'Uploading'} ${percentOf(item)}%` };
    case 'finishing': return { kind: 'working', words: 'Finishing' };
    case 'verifying': return { kind: 'working', words: 'Checking' };
    case 'added': return { kind: 'ready', words: 'Added' };
    case 'already': return { kind: 'ready', words: 'Already in your library' };
    case 'skipped': return { kind: 'unavailable', words: 'Skipped' };
    case 'failed': return { kind: 'needs-action', words: 'Needs attention' };
    case 'stopped': return { kind: 'paused', words: 'Stopped' };
  }
}

/** What the batch bar says beside its name: "12 of 40 songs". */
export function countWords(tally: Pick<Tally, 'settled' | 'total'>): string {
  return `${tally.settled} of ${songs(tally.total)}`;
}

/** Under the batch bar: the bytes, then how long is left once the speed is steady. */
export function paceWords(tally: Tally, rate: number | null): string {
  const moved = `${sizeWords(tally.doneBytes)} of ${sizeWords(tally.bytes)}`;
  const left = tally.bytes - tally.doneBytes;
  if (!rate || rate <= 0 || left <= 0) return moved;
  const time = minutes(left / rate);
  return `${moved}, ${time} left`;
}

/** The headline of the list, for each place a run can be. */
export function headline(run: Pick<RunSnapshot, 'running' | 'halt' | 'tally' | 'offline' | 'waitReason'>): string {
  const { tally } = run;
  if (run.running) {
    if (!run.offline) return `Uploading ${songs(tally.total)}`;
    return run.waitReason === 'unreachable' ? 'Waiting for SelectaDJ' : 'Waiting for the connection';
  }
  const begun = tally.settled + tally.failed + tally.stopped > 0;
  if (!begun) return tally.total === 1 ? '1 song ready to upload' : `${songs(tally.total)} ready to upload`;
  if (tally.toGo + tally.stopped > 0) return `Stopped. ${tally.added} of ${songs(tally.total)} uploaded.`;
  if (tally.added === tally.total) return tally.total === 1 ? 'Your song is in your cloud library' : `All ${songs(tally.total)} are in your cloud library`;
  if (tally.added === 0) return 'No songs were added';
  return `${tally.added} of ${songs(tally.total)} added to your cloud library`;
}

/** What else happened, for the line under a finished run's headline. Empty when all were added. */
export function restWords(tally: Tally): string {
  const parts: string[] = [];
  const there = tally.already;
  if (there) parts.push(`${there} already there`);
  if (tally.skipped) parts.push(`${tally.skipped} skipped`);
  const attention = tally.failed - tally.noRoom;
  if (tally.noRoom) parts.push(`${tally.noRoom} did not fit in your Cloud storage`);
  if (attention) parts.push(`${attention} ${attention === 1 ? 'needs' : 'need'} attention`);
  if (tally.stopped) parts.push(`${tally.stopped} stopped`);
  if (!parts.length) return '';
  const said = parts.join(', ');
  return `${said[0].toUpperCase()}${said.slice(1)}.`;
}

/** The one sentence a screen reader hears when a run ends. */
export function endWords(run: Pick<RunSnapshot, 'running' | 'halt' | 'tally' | 'offline'>): string {
  return [headline(run).replace(/\.$/, ''), restWords(run.tally).replace(/\.$/, '')].filter(Boolean).join('. ') + '.';
}

/** The line above every page while a run goes on elsewhere. */
export function chipWords(run: RunSnapshot): { lead: string; rest: string } {
  const { tally } = run;
  if (run.ask || run.rights) return { lead: 'Uploads need a look', rest: '' };
  if (run.running && run.offline) {
    return {
      lead: run.waitReason === 'unreachable' ? 'Uploads are waiting for SelectaDJ' : 'Uploads are waiting for the connection',
      rest: `${tally.settled} of ${tally.total}`,
    };
  }
  if (run.running) return { lead: 'Uploading', rest: `${tally.settled} of ${tally.total}` };
  if (run.halt === 'room' && tally.toGo + tally.stopped > 0) return { lead: 'Cloud storage is full', rest: `${tally.added} of ${tally.total} uploaded` };
  // short enough to stay whole beside Carry on at 375 px wide
  if (run.kept && tally.away > 0) return { lead: 'Uploads paused', rest: `${tally.added} of ${tally.total} uploaded` };
  if (tally.toGo + tally.stopped > 0) return { lead: 'Uploads stopped', rest: `${tally.added} of ${tally.total} uploaded` };
  if (tally.failed > 0 || tally.held > 0) return { lead: 'Uploads need a look', rest: `${tally.added} of ${tally.total} added` };
  return { lead: tally.added === 1 ? '1 song added to your cloud library' : `${songs(tally.added)} added to your cloud library`, rest: '' };
}

/** Whether the chosen songs will fit, said before the start. `left` is the Cloud storage free. */
export function fitWords(needed: number, left: number): { fits: boolean; words: string } {
  if (needed <= left) return { fits: true, words: `You have ${sizeWords(left)} of Cloud storage left.` };
  return { fits: false, words: `These songs need ${sizeWords(needed)} and you have ${sizeWords(Math.max(0, left))} of Cloud storage left. SelectaDJ uploads what fits, and the rest wait for room.` };
}

/** The files a choice left out, in one sentence; empty when none were. */
export function leftOutWords(ignored: number, overflow: number, kinds: string, limit: number): string {
  const said: string[] = [];
  if (ignored) said.push(`${ignored === 1 ? '1 file was' : `${ignored} files were`} left out: SelectaDJ takes ${kinds}.`);
  if (overflow) said.push(`The list takes ${limit.toLocaleString()} songs at a time, so ${overflow === 1 ? '1 more was' : `${overflow.toLocaleString()} more were`} left out. Add ${overflow === 1 ? 'it' : 'them'} when these are done.`);
  return said.join(' ');
}
