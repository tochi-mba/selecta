import type { FailWhy, FileHandleLike, FileState, RootHandleLike } from './uploadRunState';

// The upload list kept on this device (`cloud.upload_keeps_going`), so a reload, a closed tab, a
// tab the browser discarded or a crash does not lose it.
//
// One IndexedDB database, `selecta-upload-list`, with one record per song and one per list, both
// under the list's scope (a workspace, or one venue of an organisation). A song keeps its name,
// size, the date it last changed, where it sat in a chosen folder, its fingerprint once read, the
// upload it is going into, where it got to, and, where the browser gave one, the handle that lets
// SelectaDJ read the file again (Chrome and Edge). Never a byte of audio, and nothing in it is
// sent anywhere: the copies songs keep with `cloud.upload_resume` live apart, in this site's private
// file storage (uploadCopies.ts). Only the tab that has the list writes it (uploadKeep.ts holds a
// Web Lock).
// Where IndexedDB is missing or failing the list simply lives in the tab, as before.

export type KeptRow = {
  scope: string;
  /** The list's own key for the file: its place in a folder, size and last change (uploadFiles.ts). */
  key: string;
  order: number;
  name: string;
  size: number;
  lastModified: number;
  /** The file's kind as the browser said it, for a copy read back after a reload. */
  type?: string;
  handle?: FileHandleLike;
  root?: RootHandleLike;
  sha?: string;
  /** The upload this song was going into, so the page never lists it as one that did not finish. */
  upload?: string;
  state: FileState;
  held: boolean;
  why?: FailWhy;
  detail?: string;
  keepCopy: boolean;
  /** The stored song an added upload became (`cloud.upload_pipeline`). */
  asset?: string;
  /** The server's reason a song was not taken. */
  code?: string;
};

export type KeptList = {
  scope: string;
  savedAt: number;
  /** The list was uploading when it was last written: a reload soon after carries on by itself. */
  running: boolean;
  duplicates: 'undecided' | 'skip' | 'keep';
};

const NAME = 'selecta-upload-list';
const VERSION = 1;
const ROWS = 'rows';
const LISTS = 'lists';

let opening: Promise<IDBDatabase | null> | null = null;

function open(): Promise<IDBDatabase | null> {
  opening ??= new Promise<IDBDatabase | null>((resolve) => {
    try {
      if (typeof indexedDB === 'undefined' || !indexedDB) { resolve(null); return; }
      const asked = indexedDB.open(NAME, VERSION);
      asked.onupgradeneeded = () => {
        const db = asked.result;
        if (!db.objectStoreNames.contains(ROWS)) db.createObjectStore(ROWS, { keyPath: ['scope', 'key'] }).createIndex('scope', 'scope');
        if (!db.objectStoreNames.contains(LISTS)) db.createObjectStore(LISTS, { keyPath: 'scope' });
      };
      asked.onsuccess = () => {
        const db = asked.result;
        // another version of the site wants the database: let it, and open again next time
        db.onversionchange = () => { db.close(); opening = null; };
        resolve(db);
      };
      asked.onerror = () => resolve(null);
      asked.onblocked = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
  return opening;
}

function done(transaction: IDBTransaction): Promise<boolean> {
  return new Promise((resolve) => {
    transaction.oncomplete = () => resolve(true);
    transaction.onerror = () => resolve(false);
    transaction.onabort = () => resolve(false);
  });
}

/** The list kept for `scope`, or null when there is none (or no IndexedDB). */
export async function readKept(scope: string): Promise<{ list: KeptList; rows: KeptRow[] } | null> {
  const db = await open();
  if (!db) return null;
  try {
    const transaction = db.transaction([ROWS, LISTS], 'readonly');
    const list = await new Promise<KeptList | undefined>((resolve) => {
      const asked = transaction.objectStore(LISTS).get(scope);
      asked.onsuccess = () => resolve(asked.result as KeptList | undefined);
      asked.onerror = () => resolve(undefined);
    });
    const rows = await new Promise<KeptRow[]>((resolve) => {
      const asked = transaction.objectStore(ROWS).index('scope').getAll(scope);
      asked.onsuccess = () => resolve((asked.result as KeptRow[] | undefined) ?? []);
      asked.onerror = () => resolve([]);
    });
    if (!list || !rows.length) return null;
    return { list, rows: rows.sort((one, other) => one.order - other.order) };
  } catch {
    return null;
  }
}

/** Write what changed: songs to put, keys to drop, and the list's own record. One transaction,
 * so a reload never finds half of one change. False when nothing could be written. */
export async function writeKept(scope: string, put: readonly KeptRow[], drop: readonly string[], list: KeptList | null): Promise<boolean> {
  if (!put.length && !drop.length && !list) return true;
  const db = await open();
  if (!db) return false;
  try {
    const transaction = db.transaction([ROWS, LISTS], 'readwrite');
    const rows = transaction.objectStore(ROWS);
    for (const key of drop) rows.delete([scope, key]);
    for (const row of put) rows.put(row);
    if (list) transaction.objectStore(LISTS).put(list);
    return await done(transaction);
  } catch {
    return false;
  }
}

/** Forget the list kept for `scope`. */
export async function forgetKept(scope: string): Promise<void> {
  const db = await open();
  if (!db) return;
  try {
    const transaction = db.transaction([ROWS, LISTS], 'readwrite');
    const rows = transaction.objectStore(ROWS);
    const keys = await new Promise<IDBValidKey[]>((resolve) => {
      const asked = rows.index('scope').getAllKeys(scope);
      asked.onsuccess = () => resolve(asked.result ?? []);
      asked.onerror = () => resolve([]);
    });
    for (const key of keys) rows.delete(key);
    transaction.objectStore(LISTS).delete(scope);
    await done(transaction);
  } catch {
    // nothing kept, or nothing to keep with
  }
}

/** Sign-out, or the account changed: every list kept on this device goes. */
export async function forgetEveryKept(): Promise<void> {
  const db = await open();
  if (!db) return;
  try {
    const transaction = db.transaction([ROWS, LISTS], 'readwrite');
    transaction.objectStore(ROWS).clear();
    transaction.objectStore(LISTS).clear();
    await done(transaction);
  } catch {
    // nothing kept
  }
}
