import { askReadAccess } from '../../media/withTimeout';
import { AUDIO_ENDINGS, isAudioFile } from './uploadFiles';
import { MOVED } from './uploadPageWords';
import { attachFile, type Entry, type FileHandleLike, type RootHandleLike, type Run, type UploadItem } from './uploadRunState';

// Choosing songs so they can be read again after a reload (`cloud.upload_keeps_going`).
//
// Chrome and Edge give a handle for each file chosen with their own pickers (`showOpenFilePicker`,
// `showDirectoryPicker`) or dropped on the page (`DataTransferItem.getAsFileSystemHandle`). A handle
// can be kept in IndexedDB and, after a reload, read again once the browser allows it: at once
// where the person chose "Allow on every visit" or the tab was only reloaded, else after one
// prompt that restores every file and folder the site had (Chrome 122 and later). Firefox and
// Safari have none of this; there the plain file input stays, and a kept list asks for the same
// files to be chosen again, or, with `cloud.upload_resume`, reads the copy each song keeps on the
// device (uploadCopies.ts).

/** A chosen file, with where it can be read again when the browser gave that. */
export type Chosen = {
  file: File;
  /** Its place in the chosen folder ("Crates/House/a.flac"), or its name. */
  path: string;
  handle?: FileHandleLike;
  /** The chosen folder whose permission covers it; none for a file chosen on its own. */
  root?: RootHandleLike;
};

/** What one choice gave: the files to list, and how many files in its folders were left out
 * unread because they are not music, so the page can say so as it does for the plain picker. */
export type Picked = { chosen: Chosen[]; skipped: number };

type DirectoryLike = RootHandleLike & { kind: 'directory'; values: () => AsyncIterable<FileHandleLike | DirectoryLike> };

type PickerWindow = Window & {
  showOpenFilePicker?: (options?: unknown) => Promise<FileHandleLike[]>;
  showDirectoryPicker?: (options?: unknown) => Promise<DirectoryLike>;
};

/** A folder is read this far and no further, so a whole drive chosen by mistake ends. */
const WALK_LIMIT = 20_000;
/** Files read at once while a choice is turned into the list. */
const READ_AT_ONCE = 16;

const picker = (): PickerWindow | null => (typeof window === 'undefined' ? null : (window as PickerWindow));

/** Whether this browser gives files SelectaDJ can read again after a reload. */
export function keepsHandles(): boolean {
  const here = picker();
  return Boolean(here && typeof here.showOpenFilePicker === 'function' && typeof here.showDirectoryPicker === 'function');
}

const isAbort = (problem: unknown) => (problem as { name?: string } | null)?.name === 'AbortError';

/** One picker id, so the browser opens where the last choice was made. */
const PICKER_ID = 'selecta-upload';
const ACCEPT = { 'audio/*': [...AUDIO_ENDINGS].map((ending) => `.${ending}`) };

/** `work` for every item, a few at a time, keeping the answers that came back. */
export async function inTurns<T, R>(items: readonly T[], work: (item: T) => Promise<R | null>): Promise<R[]> {
  const found: (R | null)[] = new Array(items.length).fill(null);
  let next = 0;
  await Promise.all(Array.from({ length: Math.min(READ_AT_ONCE, items.length) }, async () => {
    for (;;) {
      const at = next++;
      if (at >= items.length) return;
      found[at] = await work(items[at]).catch(() => null); // a song whose work fails is left out of what was read
    }
  }));
  return found.filter((one): one is R => one !== null);
}

async function fromFileHandles(handles: readonly FileHandleLike[]): Promise<Chosen[]> {
  return inTurns(handles, async (handle) => {
    const file = await handle.getFile();
    return { file, path: file.name, handle, root: handle };
  });
}

/** Every music file in a folder, all the way down, with its place in it, and how many other files
 * were passed over (T-20261130-1e0a). */
async function walk(folder: DirectoryLike): Promise<{ found: { handle: FileHandleLike; path: string }[]; skipped: number }> {
  const found: { handle: FileHandleLike; path: string }[] = [];
  let skipped = 0;
  const waiting: { folder: DirectoryLike; path: string }[] = [{ folder, path: folder.name }];
  let seen = 0;
  while (waiting.length && seen < WALK_LIMIT) {
    const next = waiting.shift()!;
    try {
      for await (const child of next.folder.values()) {
        seen += 1;
        if (seen > WALK_LIMIT) break;
        const path = `${next.path}/${child.name}`;
        if (child.kind === 'directory') waiting.push({ folder: child as DirectoryLike, path });
        // only music is read: a folder of artwork and notes costs nothing
        else if (isAudioFile({ name: child.name })) found.push({ handle: child as FileHandleLike, path });
        else skipped += 1;
      }
    } catch {
      // a folder that cannot be read is left out; the rest are still listed
    }
  }
  return { found, skipped };
}

async function fromFolder(folder: DirectoryLike): Promise<Picked> {
  const { found, skipped } = await walk(folder);
  const chosen = await inTurns(found, async ({ handle, path }) => ({ file: await handle.getFile(), path, handle, root: folder }));
  return { chosen, skipped };
}

/** How a picker is opened. `bare`: with none of the optional choices (where it starts, its memory
 * of the last folder, the music filter), for a browser that refused them (`cloud.upload_resume`). */
type PickHow = { bare?: boolean };

/** Files chosen with the browser's own picker. Null when the person closed it; throws when the
 * browser refused it, so the plain picker can be used instead. */
export async function pickFiles(how: PickHow = {}): Promise<Picked | null> {
  const open = picker()?.showOpenFilePicker;
  if (!open) throw new Error('No file picker here.');
  try {
    const handles = await open(how.bare ? { multiple: true } : { multiple: true, id: PICKER_ID, startIn: 'music', types: [{ description: 'Music', accept: ACCEPT }] });
    // anything chosen that is not music is left out, and counted, where the list takes it
    return { chosen: await fromFileHandles(handles), skipped: 0 };
  } catch (problem) {
    if (isAbort(problem)) return null;
    throw problem;
  }
}

/** A folder chosen with the browser's own picker, read all the way down. */
export async function pickFolder(how: PickHow = {}): Promise<Picked | null> {
  const open = picker()?.showDirectoryPicker;
  if (!open) throw new Error('No folder picker here.');
  try {
    return await fromFolder(await open(how.bare ? { mode: 'read' } : { id: PICKER_ID, mode: 'read', startIn: 'music' }));
  } catch (problem) {
    if (isAbort(problem)) return null;
    throw problem;
  }
}

/** The handles of a drop, asked for inside the drop event (the browser empties the drop as soon as
 * it ends). Null where the browser gives none, so the drop is read the plain way. `orFiles`
 * (`cloud.upload_resume`): an item the browser gives no handle for (a file dragged from another
 * app or a download bar) is still taken, as a plain file, rather than dropped without a word. */
export function handlesFromDrop(transfer: DataTransfer | null, orFiles = false): Promise<Picked> | null {
  if (!transfer || typeof DataTransferItem === 'undefined' || !('getAsFileSystemHandle' in DataTransferItem.prototype)) return null;
  const items = Array.from(transfer.items ?? []).filter((item) => item.kind === 'file');
  // an item that gives no handle is taken as a plain file below, or left out
  const asked = items.map((item) => (item as DataTransferItem & { getAsFileSystemHandle: () => Promise<unknown> }).getAsFileSystemHandle().catch(() => null));
  // the plain file is taken now too: after the drop event the browser gives nothing
  const plain = orFiles ? items.map((item) => { try { return item.getAsFile(); } catch { return null; } }) : [];
  if (!asked.length) return null;
  return (async () => {
    const handles = await Promise.all(asked);
    const chosen: Chosen[] = [];
    const loose: FileHandleLike[] = [];
    handles.forEach((handle, at) => {
      const kind = (handle as { kind?: string } | null)?.kind;
      if (kind === 'directory') return;
      // anything that is not music is left out (and said) where the list takes it
      if (kind === 'file') loose.push(handle as FileHandleLike);
      else if (plain[at]) chosen.push({ file: plain[at]!, path: plain[at]!.name });
    });
    let skipped = 0;
    for (const handle of handles) {
      if ((handle as { kind?: string } | null)?.kind !== 'directory') continue;
      const folder = await fromFolder(handle as DirectoryLike);
      chosen.push(...folder.chosen);
      skipped += folder.skipped;
    }
    chosen.push(...await fromFileHandles(loose));
    return { chosen, skipped };
  })();
}

// --- reading kept files again ----------------------------------------------------------------------

export type Access = 'granted' | 'ask' | 'denied';

async function allowed(handle: RootHandleLike): Promise<Access> {
  if (!handle.queryPermission) return 'granted';
  try {
    const state = await handle.queryPermission({ mode: 'read' });
    return state === 'granted' ? 'granted' : state === 'denied' ? 'denied' : 'ask';
  } catch {
    return 'ask';
  }
}

/** Whether every one of these may be read now, without a prompt. */
export async function allAllowed(handles: readonly RootHandleLike[]): Promise<boolean> {
  const answers = await inTurns(handles, async (handle) => allowed(handle));
  return answers.length === handles.length && answers.every((answer) => answer === 'granted');
}

/** How many prompts one press may raise: the first restores every file and folder the site had,
 * so a second is needed only where the browser asks per folder. */
const PROMPTS_AT_MOST = 3;

/** Ask the browser to let SelectaDJ read these again, from a press. Returns which may be read.
 * The first prompt (Chrome 122 and later) covers every handle the site had, so the rest are only
 * checked, never asked about one by one. */
export async function askAgain(handles: readonly RootHandleLike[]): Promise<Set<RootHandleLike>> {
  const yes = new Set<RootHandleLike>();
  let left = [...new Set(handles)];
  if (!left.length) return yes;
  // asked first, while the press still counts as one: a browser lets a page ask only then
  // (a handle it already allows answers at once, with no prompt)
  if ((await askReadAccess(left[0])) !== 'granted') return yes;
  for (let prompt = 1; left.length; prompt += 1) {
    const answers = await inTurns(left, async (handle) => ({ handle, access: await allowed(handle) }));
    for (const { handle, access } of answers) if (access === 'granted') yes.add(handle);
    left = answers.filter(({ access }) => access === 'ask').map(({ handle }) => handle);
    // a browser that asks per folder: a few more, while it still takes the press as recent
    if (!left.length || prompt >= PROMPTS_AT_MOST) break;
    if ((await askReadAccess(left[0])) !== 'granted') break;
  }
  return yes;
}

/** Which of these the browser lets SelectaDJ read now, without asking. */
async function grantedNow(handles: readonly RootHandleLike[]): Promise<Set<RootHandleLike>> {
  const answers = await inTurns(handles, async (handle) => ({ handle, access: await allowed(handle) }));
  return new Set(answers.filter(({ access }) => access === 'granted').map(({ handle }) => handle));
}

/** A kept song read again: its file, or why not. 'ask' the browser has not allowed it (yet): a
 * press can ask again, and nothing has to be chosen again. 'gone' the file moved or was removed. */
export type ReadBack = { file: File | null; why: 'read' | 'ask' | 'gone' };

const notAllowed = (problem: unknown) => ['NotAllowedError', 'SecurityError'].includes((problem as { name?: string } | null)?.name ?? '');

/** Read kept songs through their handles (`cloud.upload_resume`). `ask`, from a press: the browser
 * is asked first, once for every kept file and folder where it can; otherwise only what it already
 * allows is read, with no prompt. Every folder or file is asked about once, however many songs
 * share it. */
export async function readAgain<T extends { handle?: FileHandleLike; root?: RootHandleLike }>(entries: readonly T[], ask: boolean): Promise<Map<T, ReadBack>> {
  const covers = (entry: T): RootHandleLike => entry.root ?? entry.handle!;
  const roots = [...new Set(entries.filter((entry) => entry.handle).map(covers))];
  const may = ask ? await askAgain(roots) : await grantedNow(roots);
  const answers = await inTurns(entries, async (entry): Promise<[T, ReadBack]> => {
    if (!entry.handle || !may.has(covers(entry))) return [entry, { file: null, why: 'ask' }];
    try {
      return [entry, { file: await entry.handle.getFile(), why: 'read' }];
    } catch (problem) {
      // a browser that took the permission back meanwhile asks again; anything else is the file
      return [entry, { file: null, why: notAllowed(problem) ? 'ask' : 'gone' }];
    }
  });
  return new Map(answers);
}

/** Songs whose file went away and that wait to be read again through their handles. */
export function waitingToRead(run: Run): [number, Entry][] {
  return [...run.entries].filter(([id, entry]) => !entry.file && entry.handle && run.items.get(id)?.away === 'ask');
}

/** Put back what reading those songs again gave: a file read is attached, a song no longer there
 * asks to be chosen again. True when some still wait for a press. */
export function takeReadBack(run: Run, asked: readonly [number, Entry][], back: ReadonlyMap<Entry, ReadBack>): boolean {
  let waiting = false;
  for (const [id, entry] of asked) {
    const answer = back.get(entry);
    const item = run.items.get(id);
    if (!answer || !item || run.entries.get(id) !== entry) continue;
    if (answer.file) attachFile(run, id, answer.file, { keep: 'handle' });
    else if (answer.why === 'gone') run.items.set(id, { ...item, away: 'choose', detail: MOVED } satisfies UploadItem);
    else waiting = true;
  }
  return waiting;
}
