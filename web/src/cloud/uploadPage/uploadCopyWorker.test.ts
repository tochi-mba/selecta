import { readFileSync } from 'node:fs';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { copyServer, writeCopy, type CopyAnswer, type CopyFolder, type CopyRequest } from './uploadCopyWorker';

// Device copies in Safari before 26 (T-20261130-d667): the page has no writable stream for its
// private storage there, so a module worker writes each copy with a sync access handle.

/** A private file system in memory. `sync`: files give a sync access handle (Safari 15.2 and
 * later). `takes`: the most bytes one write keeps (a full device keeps fewer than it was given).
 * `onWrite`: called before each write. */
function device({ sync = true, takes = Infinity, onWrite = () => {} }: { sync?: boolean; takes?: number; onWrite?: () => void } = {}) {
  const files = new Map<string, Uint8Array>();
  const calls: string[] = [];
  const folder = (path: string): CopyFolder => ({
    getDirectoryHandle: async (name) => folder(`${path}/${name}`),
    getFileHandle: async (name) => {
      const key = `${path}/${name}`;
      if (!files.has(key)) files.set(key, new Uint8Array());
      if (!sync) return {};
      return {
        createSyncAccessHandle: async () => ({
          write: (data: Uint8Array, { at }: { at: number }) => {
            onWrite();
            const kept = Math.min(data.length, takes);
            const before = files.get(key)!;
            const after = new Uint8Array(Math.max(before.length, at + kept));
            after.set(before);
            after.set(data.subarray(0, kept), at);
            files.set(key, after);
            calls.push(`write ${at} ${kept}`);
            return kept;
          },
          // older Safari answers with a promise
          truncate: async (size: number) => { files.set(key, files.get(key)!.slice(0, size)); calls.push(`truncate ${size}`); },
          flush: () => { calls.push('flush'); },
          close: async () => { calls.push('close'); },
        }),
      };
    },
  });
  return { root: folder(''), files, calls, text: (path: string) => new TextDecoder().decode(files.get(path)) };
}

const COPY = '/upload-copies/list-a/song-b';
const request = (file: Blob, chunk = 4) => ({ folder: 'list-a', name: 'song-b', file, chunk });

describe('the worker that writes a copy', () => {
  it('writes the song a piece at a time at its place, over any earlier copy', async () => {
    const here = device();
    here.files.set(COPY, new TextEncoder().encode('an earlier, longer copy'));
    await writeCopy(here.root, request(new Blob(['0123456789'])), () => false);
    expect(here.text(COPY)).toBe('0123456789');
    expect(here.calls).toEqual(['truncate 0', 'write 0 4', 'write 4 4', 'write 8 2', 'flush', 'close']);
  });

  it('stops between pieces and still lets go of the file', async () => {
    const here = device();
    let pieces = 0;
    const stopping = writeCopy(here.root, request(new Blob(['0123456789'])), () => pieces++ > 0);
    await expect(stopping).rejects.toMatchObject({ name: 'AbortError' });
    expect(here.calls).toEqual(['truncate 0', 'write 0 4', 'close']);
  });

  it('says so where the browser has no sync access handle, or the device keeps less', async () => {
    await expect(writeCopy(device({ sync: false }).root, request(new Blob(['01'])), () => false)).rejects.toMatchObject({ name: 'NotSupportedError' });
    const full = device({ takes: 2 });
    await expect(writeCopy(full.root, request(new Blob(['0123456789'])), () => false)).rejects.toMatchObject({ name: 'QuotaExceededError' });
    expect(full.calls.at(-1)).toBe('close');
  });

  it('answers one copy at a time, in order, and hears a stop for one still waiting', async () => {
    const here = device();
    const answers: CopyAnswer[] = [];
    const serve = copyServer(async () => here.root, (reply) => answers.push(reply));
    serve({ id: 1, ...request(new Blob(['0123456789'])) });
    serve({ id: 2, folder: 'list-a', name: 'song-c', file: new Blob(['abc']), chunk: 4 });
    serve({ id: 2, stop: true });
    await vi.waitFor(() => expect(answers).toHaveLength(2));
    expect(answers).toEqual([{ id: 1, ok: true }, { id: 2, ok: false, name: 'AbortError', message: 'The copy was stopped.' }]);
  });

  it('touches nothing but its own folder of copies, and imports nothing', () => {
    const code = readFileSync(`${process.cwd()}/src/cloud/uploadPage/uploadCopyWorker.ts`, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '');
    expect(code).not.toMatch(/^\s*import\s/m);
    expect(code).not.toMatch(/removeEntry|fetch\(|XMLHttpRequest|showOpenFilePicker|showDirectoryPicker|requestPermission/);
  });
});

describe('the page writing copies through the worker (Safari before 26)', () => {
  const storageBefore = Object.getOwnPropertyDescriptor(navigator, 'storage');

  afterEach(() => {
    vi.unstubAllGlobals();
    if (storageBefore) Object.defineProperty(navigator, 'storage', storageBefore);
    else delete (navigator as { storage?: unknown }).storage;
    vi.resetModules();
  });

  /** A browser with private storage but no writable stream from the page, whose worker runs the
   * worker's own code against `here`. */
  function safari(here: ReturnType<typeof device>, { starts = true } = {}) {
    vi.stubGlobal('isSecureContext', true);
    vi.stubGlobal('FileSystemFileHandle', class {});
    Object.defineProperty(navigator, 'storage', { configurable: true, value: { getDirectory: async () => here.root, estimate: async () => ({ quota: 1e9, usage: 0 }) } });
    const spawned: string[] = [];
    class FakeWorker extends EventTarget {
      private readonly serve = copyServer(async () => here.root, (reply) => this.dispatchEvent(new MessageEvent('message', { data: reply })));
      constructor(url: URL) {
        super();
        spawned.push(String(url));
        if (!starts) queueMicrotask(() => this.dispatchEvent(new Event('error')));
      }
      postMessage(message: CopyRequest) { if (starts) this.serve(message); }
      terminate() {}
    }
    vi.stubGlobal('Worker', FakeWorker);
    return spawned;
  }

  it('writes a copy through the worker, so a reload carries on', async () => {
    const here = device();
    const spawned = safari(here);
    const { COPY_TUNING } = await import('./uploadCopies');
    expect(COPY_TUNING.here()).toBe(true);
    await COPY_TUNING.store.write('list-a', 'song-b', new Blob(['0123456789']), new AbortController().signal);
    expect(here.text(COPY)).toBe('0123456789');
    // the bundler names the worker's own build of the file
    expect(spawned).toEqual([expect.stringMatching(/uploadCopyWorker\.ts(\?|$)/)]);
  });

  it('stops a copy part way when the page stops it', async () => {
    const stop = new AbortController();
    const here = device({ onWrite: () => stop.abort() });
    safari(here);
    const { COPY_TUNING } = await import('./uploadCopies');
    const chunk = COPY_TUNING.chunk;
    COPY_TUNING.chunk = 2;
    try {
      await expect(COPY_TUNING.store.write('list-a', 'song-b', new Blob(['0123456789']), stop.signal)).rejects.toMatchObject({ name: 'AbortError' });
    } finally {
      COPY_TUNING.chunk = chunk;
    }
    expect(here.text(COPY).length).toBeLessThan(10);
  });

  it('makes no more copies this visit once the worker cannot write, or will not start', async () => {
    safari(device({ sync: false }));
    const first = await import('./uploadCopies');
    await expect(first.COPY_TUNING.store.write('list-a', 'song-b', new Blob(['01']), new AbortController().signal)).rejects.toMatchObject({ name: 'NotSupportedError' });
    expect(first.COPY_TUNING.here()).toBe(false);
    vi.resetModules();
    safari(device(), { starts: false });
    const second = await import('./uploadCopies');
    await expect(second.COPY_TUNING.store.write('list-a', 'song-b', new Blob(['01']), new AbortController().signal)).rejects.toMatchObject({ name: 'NotSupportedError' });
    expect(second.COPY_TUNING.here()).toBe(false);
  });
});
