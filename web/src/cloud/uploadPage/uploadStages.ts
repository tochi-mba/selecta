import { flagListed } from '../../flags';
import { minutes } from '../hosted/hostedWords';
import { memberWords, SAME_IN_LIST, songs } from './uploadPageWords';
import type { RunSnapshot, Tally, UploadItem } from './uploadRunState';

// Upload music as a pipeline (`cloud.upload_pipeline`): what the page says about a run once it has
// begun, worked out from the run's own list and what the server says about each added song. Pure
// functions only, so a 5,000-song list is a few passes over an array and every rule is testable.
//
// A song's way in: sent (every byte reached storage), checked (SelectaDJ kept it as real audio),
// then, with the cloud studio, ready to mix (its analysis exists). Analysed and ready to mix are one
// fact on the server (selecta/hosted_ready.py), so the strip has three stages, not four.

/** Whether the run is shown as a pipeline. Read where nothing subscribes; components use the hook
 * in UploadPipeline.tsx so a flag that changes redraws them. */
export const takesEverything = (): boolean => flagListed('cloud.upload_pipeline');

/** Where an added song stands with the cloud studio, as `POST /api/hosted/songs/ready` says. */
export type ReadyState = 'ready' | 'working' | 'failed' | 'too_long';

/** What the server said about one added song, with when this tab first heard it was ready. */
export type Readiness = {
  state: ReadyState;
  title?: string;
  artist?: string;
  album?: string;
  songId?: number;
  /** When this tab learned it was ready, for "just became ready". */
  at?: number;
};

/** What is known about the run's added songs, by the stored song each became. */
export type ReadyBook = ReadonlyMap<string, Readiness>;

const SENT: ReadonlySet<string> = new Set(['finishing', 'verifying', 'added']);

/** A song the run is adding: not one the library already had, and not one refused before a byte
 * was sent (too big, empty). Those are said once, in their own cards. */
export function goingIn(item: UploadItem): boolean {
  if (item.state === 'already') return false;
  if (item.state === 'skipped' && item.sent < item.size) return false;
  return true;
}

/** Every byte of it reached storage: on its way to the check, checked, or refused by the check. */
export function wasSent(item: UploadItem): boolean {
  return SENT.has(item.state) || (item.state === 'skipped' && item.size > 0 && item.sent >= item.size);
}

export type StageKey = 'sent' | 'checked' | 'ready';
export type Stage = { key: StageKey; label: string; count: number; of: number };

/** The strip: how many of the songs going in are sent, checked and (with the cloud studio) ready
 * to mix. Each counts against the same whole, so the bars read left to right. */
export function stagesOf(items: readonly UploadItem[], book: ReadyBook | null): Stage[] {
  let of = 0;
  let sent = 0;
  let checked = 0;
  let ready = 0;
  for (const item of items) {
    if (!goingIn(item)) continue;
    of += 1;
    if (wasSent(item)) sent += 1;
    if (item.state !== 'added') continue;
    checked += 1;
    if (item.asset && book?.get(item.asset)?.state === 'ready') ready += 1;
  }
  const stages: Stage[] = [
    { key: 'sent', label: 'Sent', count: sent, of },
    { key: 'checked', label: 'Checked', count: checked, of },
  ];
  if (book) stages.push({ key: 'ready', label: 'Ready to mix', count: ready, of });
  return stages;
}

/** "312 of 1,240". */
export const stageWords = (stage: Pick<Stage, 'count' | 'of'>) => `${stage.count.toLocaleString()} of ${stage.of.toLocaleString()}`;

/** A song as a person knows it: "Artist - Title" from its own tags where the server has read
 * them, else its file name. */
export function labelOf(item: UploadItem, book: ReadyBook | null): string {
  const known = item.asset ? book?.get(item.asset) : undefined;
  if (known?.title) return known.artist ? `${known.artist} - ${known.title}` : known.title;
  return item.name;
}

/** "Now sending: a.mp3, b.mp3", or null while nothing is on its way. */
export function nowSending(items: readonly UploadItem[], book: ReadyBook | null, most = 2): string | null {
  const moving: string[] = [];
  let more = 0;
  for (const item of items) {
    if (item.state !== 'uploading') continue;
    if (moving.length < most) moving.push(labelOf(item, book));
    else more += 1;
  }
  if (!moving.length) return null;
  return `Now sending: ${moving.join(', ')}${more ? ` and ${more.toLocaleString()} more` : ''}`;
}

/** About how long sending has left, from the bytes still to go and the steady rate: big files
 * weigh what they weigh. Null before the rate is steady or once nothing is left to send. */
export function timeLeftWords(tally: Pick<Tally, 'bytes' | 'doneBytes'>, rate: number | null): string | null {
  const left = tally.bytes - tally.doneBytes;
  if (!rate || rate <= 0 || left <= 0) return null;
  const time = minutes(left / rate);
  return `${time[0].toUpperCase()}${time.slice(1)} left to send.`;
}

/** The headline of a run that has begun. */
export function pipelineHeadline(run: Pick<RunSnapshot, 'running' | 'halt' | 'offline' | 'waitReason' | 'tally'>, stages: readonly Stage[]): string | null {
  const going = stages[0]?.of ?? 0;
  if (run.running && run.offline) return run.waitReason === 'unreachable' ? 'Waiting for SelectaDJ' : 'Waiting for the connection';
  if (run.running) return `Adding ${songs(going)} to your cloud library`;
  if (run.tally.toGo + run.tally.stopped > 0 && run.halt === 'member') return `Paused. ${stageWords(stages[0] ?? { count: 0, of: going })} sent.`;
  return null;
}

/** What this upload adds to Cloud storage so far, and what it still has to send. */
export function runBytesOf(items: readonly UploadItem[]): { added: number; toCome: number } {
  let added = 0;
  let toCome = 0;
  for (const item of items) {
    if (item.state === 'added') added += item.size;
    else if (goingIn(item) && item.state !== 'skipped') toCome += Math.max(0, item.size - Math.min(item.sent, item.size));
  }
  return { added, toCome };
}

// --- problems -------------------------------------------------------------------------------------

export type ProblemKind = 'retry' | 'no_room' | 'not_audio' | 'too_big' | 'too_long' | 'plan_length' | 'over_limit' | 'not_analysed' | 'other';
export type Problem = { kind: ProblemKind; items: UploadItem[]; title: string; lead: string };

/** `audio_check`'s codes for a file that is not audio SelectaDJ can read. */
const NOT_AUDIO_CODES: ReadonlySet<string> = new Set(['not_audio', 'unsupported_format', 'format_mismatch', 'bad_header', 'corrupt', 'truncated', 'decode_bomb', 'empty_file']);
const ORDER: readonly ProblemKind[] = ['retry', 'no_room', 'not_audio', 'too_big', 'too_long', 'plan_length', 'over_limit', 'not_analysed', 'other'];

/** Which card a song's trouble goes in, or null for a song with none. */
export function problemOf(item: UploadItem, book: ReadyBook | null): ProblemKind | null {
  if (item.state === 'failed') return item.why === 'room' ? 'no_room' : 'retry';
  if (item.state === 'skipped') {
    const code = item.code ?? '';
    if (NOT_AUDIO_CODES.has(code)) return 'not_audio';
    if (code === 'file_too_large') return 'too_big';
    if (code === 'too_long') return 'too_long';
    // longer than the member's plan takes (storage/uploads.py PLAN_DURATION): a bigger plan takes it
    if (code === 'plan_duration') return 'plan_length';
    return 'other';
  }
  if (item.state === 'added' && item.asset) {
    const state = book?.get(item.asset)?.state;
    if (state === 'too_long') return 'over_limit';
    if (state === 'failed') return 'not_analysed';
  }
  return null;
}

const them = (count: number, one: string, many: string) => (count === 1 ? one : many);

function wordsFor(kind: ProblemKind, items: readonly UploadItem[]): { title: string; lead: string } {
  const count = items.length;
  const n = count.toLocaleString();
  switch (kind) {
    case 'retry': return {
      title: them(count, '1 song needs another try', `${n} songs need another try`),
      lead: 'Trying again carries on from where each one stopped. Each one says what went wrong.',
    };
    case 'no_room': return {
      title: them(count, '1 song did not fit in your Cloud storage', `${n} songs did not fit in your Cloud storage`),
      lead: `Make room or get more storage, then try ${them(count, 'it', 'them')} again.`,
    };
    case 'not_audio': return {
      title: them(count, '1 file is not audio SelectaDJ can read', `${n} files are not audio SelectaDJ can read`),
      lead: `${them(count, 'It was', 'They were')} not added and use none of your Cloud storage.`,
    };
    case 'too_big': return {
      title: them(count, '1 file is too big to upload', `${n} files are too big to upload`),
      lead: count === 1 && items[0].detail ? memberWords(items[0].detail)! : 'Each is over the size one upload may be, so nothing was sent.',
    };
    case 'too_long': return {
      title: them(count, '1 song is longer than an upload may be', `${n} songs are longer than an upload may be`),
      lead: `${them(count, 'It was', 'They were')} not added and use none of your Cloud storage.`,
    };
    case 'plan_length': return {
      title: them(count, '1 song is longer than your plan allows', `${n} songs are longer than your plan allows`),
      lead: count === 1 && items[0].detail ? memberWords(items[0].detail)! : 'They were not added and use none of your Cloud storage. A plan that takes longer songs can add them.',
    };
    case 'over_limit': return {
      title: them(count, '1 song is over 30 minutes', `${n} songs are over 30 minutes`),
      lead: `${them(count, 'It is', 'They are')} in your library and ${them(count, 'plays', 'play')} on ${them(count, 'its', 'their')} own. SelectaDJ prepares songs of up to 30 minutes for mixes.`,
    };
    case 'not_analysed': return {
      title: them(count, '1 song could not be analysed', `${n} songs could not be analysed`),
      lead: `${them(count, 'It is', 'They are')} in your library and ${them(count, 'plays', 'play')}, but cannot join a mix. Your Library says why, with a way to try again.`,
    };
    case 'other': return {
      title: them(count, '1 song was not added', `${n} songs were not added`),
      lead: 'Each one says why.',
    };
  }
}

/** The run's troubles, one card a reason, in the order they want doing. */
export function problemsOf(items: readonly UploadItem[], book: ReadyBook | null): Problem[] {
  const by = new Map<ProblemKind, UploadItem[]>();
  for (const item of items) {
    const kind = problemOf(item, book);
    if (!kind) continue;
    const list = by.get(kind);
    if (list) list.push(item);
    else by.set(kind, [item]);
  }
  return ORDER.filter((kind) => by.has(kind)).map((kind) => ({ kind, items: by.get(kind)!, ...wordsFor(kind, by.get(kind)!) }));
}

/** Songs the run did not send because the library had them (or the list had them twice). */
export function duplicatesOf(items: readonly UploadItem[]): { library: number; twice: number; held: number } {
  let library = 0;
  let twice = 0;
  let held = 0;
  for (const item of items) {
    if (item.state !== 'already') continue;
    if (item.detail === SAME_IN_LIST) twice += 1;
    else library += 1;
    if (item.held) held += 1;
  }
  return { library, twice, held };
}

/** The one card for them: "40 are already in your library". */
export function duplicateWords(found: { library: number; twice: number }): string {
  const parts: string[] = [];
  if (found.library) parts.push(found.library === 1 ? '1 is already in your library' : `${found.library.toLocaleString()} are already in your library`);
  if (found.twice) parts.push(found.twice === 1 ? '1 was in this list twice' : `${found.twice.toLocaleString()} were in this list twice`);
  const said = parts.join(' and ');
  return said ? `${said[0].toUpperCase()}${said.slice(1)}` : '';
}

// --- ready now ------------------------------------------------------------------------------------

/** How many of the run's added songs are ready to mix. */
export function readyCount(items: readonly UploadItem[], book: ReadyBook | null): number {
  if (!book) return 0;
  let ready = 0;
  for (const item of items) if (item.state === 'added' && item.asset && book.get(item.asset)?.state === 'ready') ready += 1;
  return ready;
}

/** The card that says the ready ones can be mixed now. `waiting`: songs still on their way to
 * ready (not counting ones that never will be, which have their own cards). */
export function readyWords(ready: number, going: number, waiting = going - ready): { title: string; lead: string } {
  if (ready >= going) return { title: ready === 1 ? 'Your song is ready to mix' : `All ${songs(ready)} are ready to mix`, lead: 'Make a mix with them whenever you like.' };
  if (waiting <= 0) return { title: ready === 1 ? '1 song is ready to mix' : `${ready.toLocaleString()} songs are ready to mix`, lead: 'Make a mix with them whenever you like.' };
  return { title: ready === 1 ? '1 song is ready now' : `${ready.toLocaleString()} songs are ready now`, lead: 'No need to wait for the rest.' };
}

/** The line above other pages: songs sent and ready, in a few words. */
export function pipelineChipRest(stages: readonly Stage[]): string {
  const [sent, , ready] = stages;
  if (!sent) return '';
  return `${stageWords(sent)} sent${ready && ready.count > 0 ? `, ${ready.count.toLocaleString()} ready to mix` : ''}`;
}

// --- just became ready ----------------------------------------------------------------------------

export type Album = {
  key: string;
  title: string;
  /** Who it is by, for an album; null for a folder or an artist's songs. */
  by: string | null;
  count: number;
  /** A song of it, for the catalogue's cover. */
  songId: number | null;
  /** When its newest song became ready. */
  at: number;
};

/** Ready songs as a person thinks of them: by album tag, else the folder they came from, else
 * their artist; newest first. */
export function albumsOf(items: readonly UploadItem[], book: ReadyBook | null, most = 6): Album[] {
  if (!book) return [];
  const groups = new Map<string, { title: string; artists: Map<string, number>; count: number; songId: number | null; at: number; album: boolean }>();
  for (const item of items) {
    if (item.state !== 'added' || !item.asset) continue;
    const known = book.get(item.asset);
    if (known?.state !== 'ready') continue;
    const album = known.album?.trim();
    const artist = known.artist?.trim();
    const [key, title] = album ? [`a\u0000${album.toLowerCase()}`, album]
      : item.folder ? [`f\u0000${item.folder.toLowerCase()}`, item.folder]
        : artist ? [`r\u0000${artist.toLowerCase()}`, artist]
          : ['o', 'Other songs'];
    const group = groups.get(key) ?? { title, artists: new Map<string, number>(), count: 0, songId: null, at: 0, album: Boolean(album) };
    group.count += 1;
    group.at = Math.max(group.at, known.at ?? 0);
    group.songId ??= known.songId ?? null;
    if (artist) group.artists.set(artist, (group.artists.get(artist) ?? 0) + 1);
    groups.set(key, group);
  }
  const albums: Album[] = [...groups].map(([key, group]) => {
    let by: string | null = null;
    let best = 0;
    for (const [artist, count] of group.artists) if (count > best) { by = artist; best = count; }
    return { key, title: group.title, by: group.album ? by : null, count: group.count, songId: group.songId, at: group.at };
  });
  albums.sort((a, b) => b.at - a.at || b.count - a.count || a.title.localeCompare(b.title));
  return albums.slice(0, most);
}

/** Up to two letters for a tile with no cover: "Made in Lagos" is "ML". */
export function initialsOf(title: string): string {
  const words = title.split(/[\s_\-.]+/).map((word) => word.replace(/[^\p{L}\p{N}]/gu, '')).filter(Boolean);
  const letters = (words.length > 1 ? [words[0], words[words.length - 1]] : words).map((word) => word[0].toUpperCase());
  return letters.join('').slice(0, 2) || '#';
}

/** Which of the page's tints a tile takes, from its key, so one album keeps one colour. */
export function tintOf(key: string, tints: number): number {
  let hash = 0;
  for (let index = 0; index < key.length; index += 1) hash = (hash * 31 + key.charCodeAt(index)) >>> 0;
  return hash % Math.max(1, tints);
}
