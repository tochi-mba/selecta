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
export const SAME_IN_LIST = 'The same as another song in this list.';
export const SERVICE_DOWN = 'SelectaDJ is not answering right now. Your songs are still listed here. Carry on in a moment.';
export const DECLINED = 'Nothing was uploaded, because the upload statement was not confirmed.';
export const RIGHTS_FIRST = 'Agree to the upload statement, then start again.';

/** One song's state: the mark it carries (ui/controls Status) and its words. */
export function stateOf(item: UploadItem): { kind: StatusKind; words: string } {
  switch (item.state) {
    case 'waiting': return { kind: 'queued', words: 'Waiting' };
    case 'checking': return { kind: 'working', words: 'Checking' };
    case 'uploading': return { kind: 'working', words: `${item.resumed ? 'Carrying on' : 'Uploading'} ${percentOf(item)}%` };
    case 'finishing': return { kind: 'working', words: 'Finishing' };
    case 'added': return { kind: 'ready', words: 'Added' };
    case 'already': return { kind: 'ready', words: 'Already in your library' };
    case 'skipped': return { kind: 'unavailable', words: 'Skipped' };
    case 'failed': return { kind: 'needs-action', words: 'Needs attention' };
    case 'stopped': return { kind: 'paused', words: 'Stopped' };
  }
}

/** What the batch bar says beside its name: "12 of 40 songs". */
export function countWords(tally: Tally): string {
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
