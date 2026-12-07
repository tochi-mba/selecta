import { flagListed } from '../../flags';
import { browserPacing } from '../cloudUploadPacing';
import type { CopyAnswer, CopyRequest } from './uploadCopyWorker';
import { everyRun, existingRun, patch, publish, subscribeRuns, type Entry, type Run, type UploadItem } from './uploadRunState';

// The copy each song keeps on the device (`cloud.upload_resume`), so a reload carries on with no
// choosing again where the browser keeps no handles (Safari, Firefox), and on phones, where kept
// handles are not proven to last.
//
// - Where: this site's own private storage on the device, the origin private file system
//   (`navigator.storage.getDirectory`), one folder a list. A copy is made from the File the browser
//   gave when the song was chosen; nothing here holds or touches a handle to the member's own files.
// - How much: a share of the room the browser reports (`navigator.storage.estimate`), and never
//   more than a few gigabytes, so the device keeps room for everything else. Songs are copied one at
//   a time in list order, the next ones first. A song that does not fit now waits until earlier ones
//   finish and their copies go; meanwhile the page names the songs a reload would ask for again.
// - How long: a copy goes the moment its song is finished with (added, set aside, refused for good),
//   taken out of the list, the list cleared, or on sign-out. A list that comes back after a reload
//   reads its copies (uploadKeep.ts), and anything in its folder that no song names is removed then.
// - Which browsers: those that can write that storage from the page (`createWritable`: Chrome and
//   Edge 86, Firefox 111, Safari 26), and Safari from 15.2, where a small module worker writes each
//   copy with a sync access handle (uploadCopyWorker.ts, T-20261130-d667). Elsewhere, or where that
//   worker cannot write, nothing is copied and a reload asks for the songs again, as before.
// - `persist()` is not asked for: a copy lives minutes to hours, Chrome and Safari give the same
//   room either way, and Firefox would put a prompt in front of the member for it.

/** Whether a reload carries on with no choosing again where it can. */
export const resumes = (): boolean => flagListed('cloud.upload_keeps_going') && flagListed('cloud.upload_resume');

/** Where copies are kept. The real one is the origin private file system; tests and the harness
 * give one in memory. */
export type CopyStore = {
  /** Room left for this site in bytes, as the browser reports it, or null when it does not say. */
  room: () => Promise<number | null>;
  /** The copies in one list's folder, by name; null for one that cannot be read. */
  list: (folder: string) => Promise<Map<string, Blob | null>>;
  /** Write one copy, whole, or throw (and leave nothing usable behind). */
  write: (folder: string, name: string, file: Blob, signal: AbortSignal) => Promise<void>;
  remove: (folder: string, name: string) => Promise<void>;
  removeFolder: (folder: string) => Promise<void>;
  removeAll: () => Promise<void>;
};

const GB = 1_000_000_000;

// --- the origin private file system ---------------------------------------------------------------

type OpfsWritable = { write: (data: BufferSource) => Promise<void>; close: () => Promise<void>; abort?: () => Promise<void> };
type OpfsFile = { kind: 'file'; name: string; getFile: () => Promise<File>; createWritable?: () => Promise<OpfsWritable> };
type OpfsFolder = {
  kind: 'directory';
  name: string;
  getDirectoryHandle: (name: string, options?: { create?: boolean }) => Promise<OpfsFolder>;
  getFileHandle: (name: string, options?: { create?: boolean }) => Promise<OpfsFile>;
  removeEntry: (name: string, options?: { recursive?: boolean }) => Promise<void>;
  values: () => AsyncIterable<OpfsFile | OpfsFolder>;
};

/** Every list's folder sits in this one, away from the media cache's own `cache-` files. */
const COPIES = 'upload-copies';

async function opfsRoot(): Promise<OpfsFolder | null> {
  try {
    const storage = navigator.storage as StorageManager & { getDirectory?: () => Promise<unknown> };
    return storage?.getDirectory ? ((await storage.getDirectory()) as OpfsFolder) : null;
  } catch {
    return null;
  }
}

async function folderHandle(folder: string | null, create: boolean): Promise<OpfsFolder | null> {
  try {
    const root = await opfsRoot();
    const copies = root ? await root.getDirectoryHandle(COPIES, { create }) : null;
    return copies && folder ? await copies.getDirectoryHandle(folder, { create }) : copies;
  } catch {
    // not there yet, or no private storage here
    return null;
  }
}

/** Whether the page itself has a writable stream for a file in its private storage. */
function pageWrites(): boolean {
  const handle = (globalThis as { FileSystemFileHandle?: { prototype: object } }).FileSystemFileHandle;
  return Boolean(handle && 'createWritable' in handle.prototype);
}

/** Whether this browser can write a copy: its private storage, and a writable stream for a file in
 * it from the page, or else (Safari before 26) the worker's sync access handle, until it fails. */
function opfsWritable(): boolean {
  if (typeof navigator === 'undefined' || typeof window === 'undefined' || !window.isSecureContext) return false;
  const storage = navigator.storage as (StorageManager & { getDirectory?: unknown }) | undefined;
  if (typeof storage?.getDirectory !== 'function') return false;
  return pageWrites() || (workerWrites && typeof Worker === 'function');
}

// --- Safari before 26: a worker writes the copy ---------------------------------------------------

/** Whether the worker may still write copies this visit: it stops for good once it cannot. */
let workerWrites = true;
let copyWorker: Worker | null = null;
let nextCopy = 1;

function spawnCopyWorker(): Worker | null {
  if (copyWorker || !workerWrites) return copyWorker;
  try {
    copyWorker = new Worker(new URL('./uploadCopyWorker.ts', import.meta.url), { type: 'module' });
  } catch {
    workerWrites = false;
  }
  return copyWorker;
}

/** Write one copy through the worker, or throw as the page's own write does. */
function writeInWorker(folder: string, name: string, file: Blob, signal: AbortSignal): Promise<void> {
  const worker = spawnCopyWorker();
  if (!worker) return Promise.reject(new DOMException('This browser cannot write its private storage here.', 'NotSupportedError'));
  const id = nextCopy++;
  return new Promise((resolve, reject) => {
    const done = () => {
      worker.removeEventListener('message', heard);
      worker.removeEventListener('error', broke);
      signal.removeEventListener('abort', stop);
    };
    const heard = (event: MessageEvent<CopyAnswer>) => {
      if (event.data?.id !== id) return;
      done();
      if (event.data.ok) { resolve(); return; }
      // no sync access handle here: no more copies this visit, and the page says what a reload does
      if (event.data.name === 'NotSupportedError') workerWrites = false;
      reject(new DOMException(event.data.message, event.data.name));
    };
    const broke = () => {
      done();
      // a worker that will not start (or fell over) makes no more copies this visit
      workerWrites = false;
      worker.terminate();
      if (copyWorker === worker) copyWorker = null;
      reject(new DOMException('The copy could not be written.', 'NotSupportedError'));
    };
    const stop = () => worker.postMessage({ id, stop: true } satisfies CopyRequest);
    worker.addEventListener('message', heard);
    worker.addEventListener('error', broke);
    signal.addEventListener('abort', stop, { once: true });
    worker.postMessage({ id, folder, name, file, chunk: COPY_TUNING.chunk } satisfies CopyRequest);
  });
}

const opfsStore: CopyStore = {
  room: async () => {
    const storage = typeof navigator === 'undefined' ? undefined : navigator.storage;
    if (!storage?.estimate) return null;
    const { quota, usage } = await storage.estimate();
    return typeof quota === 'number' ? Math.max(0, quota - (usage ?? 0)) : null;
  },
  list: async (folder) => {
    const found = new Map<string, Blob | null>();
    const dir = await folderHandle(folder, false);
    if (!dir) return found;
    for await (const entry of dir.values()) {
      if (entry.kind !== 'file') continue;
      found.set(entry.name, await entry.getFile().catch(() => null)); // an unreadable copy is null, and readCopies removes it
    }
    return found;
  },
  write: async (folder, name, file, signal) => {
    if (!pageWrites()) return writeInWorker(folder, name, file, signal);
    const dir = await folderHandle(folder, true);
    if (!dir) throw new Error('This browser keeps no private storage here.');
    const handle = await dir.getFileHandle(name, { create: true });
    if (!handle.createWritable) throw new Error('This browser cannot write its private storage from the page.');
    const writable = await handle.createWritable();
    try {
      // a piece at a time, so a long song never sits in memory whole and a stop is heard soon
      for (let at = 0; at < file.size; at += COPY_TUNING.chunk) {
        if (signal.aborted) throw new DOMException('The copy was stopped.', 'AbortError');
        await writable.write(new Uint8Array(await file.slice(at, Math.min(file.size, at + COPY_TUNING.chunk)).arrayBuffer()));
      }
      // the copy is there only once this closes: a reload before it leaves no half copy behind
      await writable.close();
    } catch (problem) {
      await writable.abort?.().catch(() => undefined); // nothing written is kept: a writable stream changes the file only when it is closed
      throw problem;
    }
  },
  remove: async (folder, name) => {
    const dir = await folderHandle(folder, false);
    await dir?.removeEntry(name).catch(() => undefined); // a copy left behind is never read without its list, and readCopies removes it when that list comes back
  },
  removeFolder: async (folder) => {
    const copies = await folderHandle(null, false);
    await copies?.removeEntry(folder, { recursive: true }).catch(() => undefined); // a copy left behind is never read without its list, and readCopies removes it when that list comes back
  },
  removeAll: async () => {
    const root = await opfsRoot();
    await root?.removeEntry(COPIES, { recursive: true }).catch(() => undefined); // a copy left behind is never read without its list, and readCopies removes it when that list comes back
  },
};

/** Everything a test or the harness may change; nothing else does. */
export const COPY_TUNING: {
  store: CopyStore;
  /** Whether copies can be made here at all. */
  here: () => boolean;
  /** Bytes written at once. */
  chunk: number;
  /** The most every copy together may take, on a phone and elsewhere. */
  phoneCap: number;
  cap: number;
  /** Where the browser does not say how much room there is. */
  blindCap: number;
  /** The share of the room the browser reports that copies may take. */
  share: number;
  /** How long after a change the copies are looked at again. */
  settleMs: number;
} = {
  store: opfsStore,
  here: opfsWritable,
  chunk: 4 * 1024 * 1024,
  phoneCap: 2 * GB,
  cap: 4 * GB,
  blindCap: 1 * GB,
  share: 0.5,
  settleMs: 250,
};

/** Whether this browser keeps copies, so the page can say what a reload does. */
export function copiesHere(): boolean {
  return resumes() && COPY_TUNING.here();
}

// --- names -----------------------------------------------------------------------------------------

/** A short, steady name for any text (cyrb53), so a list's place and a song's key, which hold
 * slashes and names, become safe file names, the same every visit. */
function hashOf(text: string): string {
  let one = 0xdeadbeef;
  let two = 0x41c6ce57;
  for (let at = 0; at < text.length; at += 1) {
    const code = text.charCodeAt(at);
    one = Math.imul(one ^ code, 2654435761);
    two = Math.imul(two ^ code, 1597334677);
  }
  one = Math.imul(one ^ (one >>> 16), 2246822507) ^ Math.imul(two ^ (two >>> 13), 3266489909);
  two = Math.imul(two ^ (two >>> 16), 2246822507) ^ Math.imul(one ^ (one >>> 13), 3266489909);
  return (4294967296 * (2097151 & two) + (one >>> 0)).toString(36);
}

export const copyFolder = (scope: string) => `list-${hashOf(scope)}`;
export const copyName = (key: string) => `song-${hashOf(key)}`;

// --- which songs keep a copy -------------------------------------------------------------------------

/** Copies on the device, by list, then by song key: their size. */
const made = new Map<string, Map<string, number>>();
/** Songs whose copy could not be written for a reason other than room: not tried again this visit. */
const refused = new Map<string, Set<string>>();
/** When the browser last said there is no more room: nothing more is tried until a copy goes, or
 * a minute passes (something else on the device may have made room). */
let fullAt = 0;
const FULL_FOR_MS = 60_000;

const madeFor = (scope: string) => { let keys = made.get(scope); if (!keys) { keys = new Map(); made.set(scope, keys); } return keys; };
const refusedFor = (scope: string) => { let keys = refused.get(scope); if (!keys) { keys = new Set(); refused.set(scope, keys); } return keys; };

/** A song that still needs its file after a reload: one the run has not finished with. */
function stillNeeded(item: UploadItem): boolean {
  if (item.state === 'added' || item.state === 'skipped') return false;
  // set aside as already in the library: a copy may still be asked for
  if (item.state === 'already') return item.held;
  // a file that could not be read is chosen again whatever happens
  if (item.state === 'failed') return item.why !== 'file';
  return true;
}

/** Whether a song should get a copy: its file is in this tab, and a reload could not give it back
 * by itself (no handle, or a phone, where kept handles are not proven to last). */
function wantsCopy(entry: Entry, item: UploadItem): boolean {
  if (!entry.file || entry.removed || item.away || item.keep === 'copy') return false;
  if (entry.handle && !browserPacing.phone()) return false;
  return stillNeeded(item);
}

type Song = { run: Run; id: number; entry: Entry; item: UploadItem };

let holds: (scope: string) => boolean = () => true;
let watching = false;
let busy = false;
let again = false;
let timer: ReturnType<typeof setTimeout> | null = null;
/** The copy being written now, stopped when its song no longer needs one. */
let current: { scope: string; id: number; stop: AbortController } | null = null;

function heldRuns(): Run[] {
  return everyRun().filter((run) => holds(run.scope));
}

/** What the browser last said about room, so a run redrawing its bars every moment does not ask
 * it every moment. Forgotten whenever a copy is written or goes. */
let roomSeen: { at: number; free: number | null } | null = null;
const ROOM_FRESH_MS = 5_000;

/** Room for more copies now, in bytes. */
async function roomLeft(): Promise<number> {
  if (fullAt && Date.now() - fullAt < FULL_FOR_MS) return 0;
  let held = 0;
  for (const keys of made.values()) for (const size of keys.values()) held += size;
  const cap = (browserPacing.phone() ? COPY_TUNING.phoneCap : COPY_TUNING.cap) - held;
  // no estimate: the blind cap just below is used
  if (!roomSeen || Date.now() - roomSeen.at > ROOM_FRESH_MS) roomSeen = { at: Date.now(), free: await COPY_TUNING.store.room().catch(() => null) };
  const share = roomSeen.free === null ? COPY_TUNING.blindCap - held : roomSeen.free * COPY_TUNING.share;
  return Math.max(0, Math.min(cap, share));
}

/** Say on each list whether the device is short of room for a copy of every song still to go. */
function sayShort(run: Run, short: boolean): void {
  if ((run.snapshot.copies === 'short') !== short) publish(run, { copies: short ? 'short' : null });
}

/** The next song to copy, in list order, that fits the room there is now. */
async function nextSong(): Promise<Song | null> {
  const runs = heldRuns();
  const wanted = new Map<Run, { songs: Song[]; failed: boolean }>();
  for (const run of runs) {
    const tried = refused.get(run.scope);
    const songs: Song[] = [];
    let failed = false;
    for (const id of run.order) {
      const entry = run.entries.get(id);
      const item = run.items.get(id);
      if (!entry || !item || !wantsCopy(entry, item)) continue;
      // a song whose copy could not be written stays one a reload asks for, so the page says so
      if (tried?.has(entry.key)) failed = true;
      else songs.push({ run, id, entry, item });
    }
    wanted.set(run, { songs, failed });
  }
  const room = [...wanted.values()].some(({ songs }) => songs.length) ? await roomLeft() : 0;
  let next: Song | null = null;
  for (const run of runs) {
    const { songs, failed } = wanted.get(run)!;
    const bytes = songs.reduce((sum, song) => sum + song.item.size, 0);
    sayShort(run, bytes > room || failed);
    next ??= songs.find((song) => song.item.size <= room) ?? null;
  }
  return next;
}

const isQuota = (problem: unknown) => (problem as { name?: string } | null)?.name === 'QuotaExceededError';

async function copyOne(song: Song): Promise<void> {
  const { run, id, entry } = song;
  const scope = run.scope;
  const key = entry.key;
  const file = entry.file!;
  const folder = copyFolder(scope);
  const name = copyName(key);
  const stop = new AbortController();
  current = { scope, id, stop };
  roomSeen = null;
  try {
    await COPY_TUNING.store.write(folder, name, file, stop.signal);
  } catch (problem) {
    await COPY_TUNING.store.remove(folder, name).catch(() => undefined); // a copy left behind is never read without its list, and readCopies removes it when that list comes back
    // stopped because the song finished or left the list meanwhile: nothing to remember
    if (stop.signal.aborted) return;
    if (isQuota(problem)) fullAt = Date.now();
    else refusedFor(scope).add(key);
    return;
  } finally {
    current = null;
  }
  const item = run.items.get(id);
  // finished meanwhile, taken out, or the list moved to another tab: the copy is not needed here
  if (existingRun(scope) !== run || !holds(scope) || !run.entries.has(id) || !item || !stillNeeded(item)) {
    await COPY_TUNING.store.remove(folder, name).catch(() => undefined); // a copy left behind is never read without its list, and readCopies removes it when that list comes back
    return;
  }
  madeFor(scope).set(key, file.size);
  patch(run, id, { keep: 'copy' });
}

/** Let go of every copy whose song no longer needs it. */
async function letGoFinished(): Promise<void> {
  for (const [scope, keys] of [...made]) {
    const run = existingRun(scope);
    // another tab has the list now (its copies stay for that tab), or the list went (its folder
    // went with it, in dropCopies)
    if (!run || !holds(scope)) { made.delete(scope); continue; }
    const byKey = new Map<string, number>();
    for (const [id, entry] of run.entries) byKey.set(entry.key, id);
    for (const key of [...keys.keys()]) {
      const id = byKey.get(key);
      const item = id === undefined ? undefined : run.items.get(id);
      if (item && stillNeeded(item)) continue;
      keys.delete(key);
      fullAt = 0;
      roomSeen = null;
      await COPY_TUNING.store.remove(copyFolder(scope), copyName(key)).catch(() => undefined); // a copy left behind is never read without its list, and readCopies removes it when that list comes back
      if (id !== undefined && item?.keep === 'copy') patch(run, id, { keep: undefined });
    }
  }
}

async function tick(): Promise<void> {
  if (busy) { again = true; return; }
  busy = true;
  try {
    do {
      again = false;
      if (!copiesHere()) break;
      await letGoFinished();
      const next = await nextSong();
      if (!next) continue;
      await copyOne(next);
      again = true;
    } while (again);
  } finally {
    busy = false;
  }
}

function schedule(): void {
  if (timer) return;
  timer = setTimeout(() => { timer = null; void tick(); }, COPY_TUNING.settleMs);
}

function changed(): void {
  // the song being copied finished or left the list: stop at once rather than write it all
  if (current) {
    const run = existingRun(current.scope);
    const item = run?.items.get(current.id);
    if (!run || !item || !run.entries.has(current.id) || !stillNeeded(item)) current.stop.abort();
  }
  schedule();
}

/** Start keeping copies for the lists this tab has. `mine` says whether this tab has a list. */
export function watchCopies(mine: (scope: string) => boolean): void {
  holds = mine;
  if (watching) return;
  watching = true;
  subscribeRuns(changed);
  schedule();
}

// --- after a reload, and letting go --------------------------------------------------------------------

export type CopyRow = { key: string; name: string; size: number; lastModified: number; type?: string };

/** The copies kept for a list that came back, as files named as the songs were, by song key.
 * Anything else in the list's folder (a song no longer listed, a copy a reload cut short) goes. */
export async function readCopies(scope: string, rows: readonly CopyRow[]): Promise<Map<string, File>> {
  const found = new Map<string, File>();
  if (!copiesHere()) return found;
  const folder = copyFolder(scope);
  const kept = await COPY_TUNING.store.list(folder).catch(() => new Map<string, Blob | null>());
  if (!kept.size) return found;
  const wanted = new Map(rows.map((row) => [copyName(row.key), row]));
  const keys = madeFor(scope);
  for (const [name, copy] of kept) {
    const row = wanted.get(name);
    // a copy that will not go now is tried again the next time the list comes back
    if (!row || !copy || copy.size !== row.size) { await COPY_TUNING.store.remove(folder, name).catch(() => undefined); continue; }
    found.set(row.key, new File([copy], row.name, { type: row.type ?? '', lastModified: row.lastModified }));
    keys.set(row.key, row.size);
  }
  return found;
}

/** The list for `scope` was cleared or forgotten: its copies go. */
export async function dropCopies(scope: string): Promise<void> {
  if (current?.scope === scope) current.stop.abort();
  made.delete(scope);
  refused.delete(scope);
  fullAt = 0;
  roomSeen = null;
  await COPY_TUNING.store.removeFolder(copyFolder(scope)).catch(() => undefined); // a copy left behind is never read without its list, and readCopies removes it when that list comes back
}

/** Sign-out, or the account changed: every copy on this device goes. */
export async function dropEveryCopy(): Promise<void> {
  current?.stop.abort();
  made.clear();
  refused.clear();
  fullAt = 0;
  roomSeen = null;
  await COPY_TUNING.store.removeAll().catch(() => undefined); // a copy left behind is never read without its list, and readCopies removes it when that list comes back
}

/** A store in memory, for tests and the harness: `room` bytes free, each write a moment long. */
export function memoryCopies(room: number | null, writeMs = 0): CopyStore & { folders: Map<string, Map<string, Blob>> } {
  const folders = new Map<string, Map<string, Blob>>();
  const used = () => [...folders.values()].reduce((sum, files) => sum + [...files.values()].reduce((one, blob) => one + blob.size, 0), 0);
  return {
    folders,
    room: async () => (room === null ? null : Math.max(0, room - used())),
    list: async (folder) => new Map(folders.get(folder) ?? []),
    write: async (folder, name, file, signal) => {
      if (writeMs) await new Promise((resolve) => setTimeout(resolve, writeMs));
      if (signal.aborted) throw new DOMException('The copy was stopped.', 'AbortError');
      if (room !== null && used() + file.size > room) throw new DOMException('No room.', 'QuotaExceededError');
      const files = folders.get(folder) ?? new Map<string, Blob>();
      files.set(name, file.slice(0, file.size));
      folders.set(folder, files);
    },
    remove: async (folder, name) => { folders.get(folder)?.delete(name); },
    removeFolder: async (folder) => { folders.delete(folder); },
    removeAll: async () => { folders.clear(); },
  };
}
