/** Module worker that writes a song's device copy (`cloud.upload_resume`, uploadCopies.ts) where the
 * page itself cannot: Safari before 26 has no writable stream for this site's private storage
 * (`createWritable`), only the sync access handle a dedicated worker gets (`createSyncAccessHandle`,
 * Safari 15.2 and later) (T-20261130-d667).
 *
 * Spawned by uploadCopies.ts with the Vite module-worker convention. Each request names the list's
 * folder, the copy's name and the File the browser gave when the song was chosen; the File is read a
 * piece at a time and written at its place, so a long song never sits in memory whole, and a stop
 * is heard between pieces. A copy cut short is shorter than its song, and the page throws away any
 * copy whose size is not its song's (readCopies). Nothing here touches the network or a handle to
 * the member's own files, and it imports nothing, so its bundle stays small.
 */

/** Every list's folder sits in this one (uploadCopies.ts COPIES). */
const COPIES = 'upload-copies';

export type CopyRequest = { id: number; folder: string; name: string; file: Blob; chunk: number } | { id: number; stop: true };
export type CopyAnswer = { id: number; ok: true } | { id: number; ok: false; name: string; message: string };

/** The sync access handle. Safari before 17 and Chrome before 108 answer all but `write` with a
 * promise, so each is awaited either way. */
type SyncHandle = {
  write: (data: Uint8Array, options: { at: number }) => number;
  truncate: (size: number) => void | Promise<void>;
  flush: () => void | Promise<void>;
  close: () => void | Promise<void>;
};
type CopyFile = { createSyncAccessHandle?: () => Promise<SyncHandle> };
export type CopyFolder = {
  getDirectoryHandle: (name: string, options?: { create?: boolean }) => Promise<CopyFolder>;
  getFileHandle: (name: string, options?: { create?: boolean }) => Promise<CopyFile>;
};

const problem = (message: string, name: string) => new DOMException(message, name);

/** Write `file` whole as folder/name in the copies' folder, or throw: NotSupportedError where this
 * browser has no sync access handle, AbortError when stopped, QuotaExceededError when the device
 * takes less than was given. */
export async function writeCopy(root: CopyFolder, request: { folder: string; name: string; file: Blob; chunk: number }, stopped: () => boolean): Promise<void> {
  const { folder, name, file } = request;
  const chunk = Math.max(1, request.chunk);
  const copies = await root.getDirectoryHandle(COPIES, { create: true });
  const dir = await copies.getDirectoryHandle(folder, { create: true });
  const handle = await dir.getFileHandle(name, { create: true });
  if (typeof handle.createSyncAccessHandle !== 'function') throw problem('This browser cannot write its private storage here.', 'NotSupportedError');
  const access = await handle.createSyncAccessHandle();
  try {
    // a copy left by an earlier try is written over from the start
    await access.truncate(0);
    for (let at = 0; at < file.size; at += chunk) {
      if (stopped()) throw problem('The copy was stopped.', 'AbortError');
      const bytes = new Uint8Array(await file.slice(at, Math.min(file.size, at + chunk)).arrayBuffer());
      if (access.write(bytes, { at }) !== bytes.length) throw problem('The device took less than the whole copy.', 'QuotaExceededError');
    }
    await access.flush();
  } finally {
    await access.close();
  }
}

/** The worker's answer to each request, one copy at a time in the order asked; a stop is heard at
 * once, between pieces of the copy it names. */
export function copyServer(root: () => Promise<CopyFolder>, answer: (reply: CopyAnswer) => void): (request: CopyRequest) => void {
  const stops = new Set<number>();
  let queue: Promise<void> = Promise.resolve();
  return (request) => {
    if ('stop' in request) { stops.add(request.id); return; }
    queue = queue.then(async () => {
      try {
        await writeCopy(await root(), request, () => stops.has(request.id));
        answer({ id: request.id, ok: true });
      } catch (error) {
        const { name, message } = (error ?? {}) as { name?: unknown; message?: unknown };
        answer({ id: request.id, ok: false, name: typeof name === 'string' ? name : 'Error', message: typeof message === 'string' ? message : 'The copy could not be written.' });
      } finally {
        stops.delete(request.id);
      }
    });
  };
}

type WorkerScope = {
  onmessage: ((event: MessageEvent<unknown>) => void) | null;
  postMessage: (message: CopyAnswer) => void;
};

const scope = globalThis as unknown as Partial<WorkerScope> & { window?: unknown; navigator?: { storage?: { getDirectory?: () => Promise<unknown> } } };

const isRequest = (data: unknown): data is CopyRequest => {
  if (typeof data !== 'object' || data === null || typeof (data as { id?: unknown }).id !== 'number') return false;
  const one = data as Partial<{ stop: unknown; folder: unknown; name: unknown; file: unknown; chunk: unknown }>;
  return one.stop === true || (typeof one.folder === 'string' && typeof one.name === 'string' && one.file instanceof Blob && typeof one.chunk === 'number');
};

// Only wire the message loop when running as a worker; importing this module from the page (or
// from tests) stays side-effect free.
if (typeof scope.postMessage === 'function' && scope.window === undefined) {
  const serve = copyServer(
    async () => {
      const storage = scope.navigator?.storage;
      if (!storage?.getDirectory) throw problem('This browser keeps no private storage here.', 'NotSupportedError');
      return (await storage.getDirectory()) as CopyFolder;
    },
    (reply) => (scope as WorkerScope).postMessage(reply),
  );
  (scope as WorkerScope).onmessage = (event) => {
    // a dedicated worker only hears the page that spawned it, whose messages carry no origin
    if (event.origin !== '' || !isRequest(event.data)) return;
    serve(event.data);
  };
}
