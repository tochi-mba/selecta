import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';

// cloud.connect_covers (T-20261125-c52a): while a page watches, a file's own cover is made at once
// now and then as the import checks files; nobody watching, nothing is made early.

const made = vi.hoisted(() => ({ put: [] as string[] }));
vi.mock('./artWorker', async (real) => ({
  ...(await real<typeof import('./artWorker')>()),
  artSupported: () => true,
  makeArt: async () => ({ small: new Blob(['s']), large: new Blob(['l']), hue: 10 }),
}));
vi.mock('./artStore', async (real) => ({
  ...(await real<typeof import('./artStore')>()),
  hasArt: async () => false,
  putArt: async (sha: string) => { made.put.push(sha); return true; },
}));
vi.mock('./tags', async (real) => ({
  ...(await real<typeof import('./tags')>()),
  readFilePicture: async (file: File) => (file.name === 'bare.mp3' ? null : { mime: 'image/jpeg', bytes: new ArrayBuffer(4) }),
}));

const { captureArt, PREVIEW_GAP_MS, resetArrivingCoversForTests, watchArrivingCovers } = await import('./art');
const sha = (n: number) => String(n).padStart(64, '0');
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.stubGlobal('Worker', undefined);
});
afterEach(() => {
  resetArrivingCoversForTests();
  made.put.length = 0;
  setFlags(null);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('covers arriving while files are checked', () => {
  it('makes one at once for a watcher, then waits out the gap before the next', async () => {
    const seen: (readonly string[])[] = [];
    const stop = watchArrivingCovers((shas) => seen.push(shas));
    captureArt(new File(['a'], 'a.mp3'), sha(1));
    await vi.waitFor(() => expect(seen.at(-1)).toEqual([sha(1)]));
    captureArt(new File(['b'], 'b.mp3'), sha(2));
    await settle();
    expect(seen.at(-1)).toEqual([sha(1)]);
    vi.setSystemTime(Date.now() + PREVIEW_GAP_MS);
    captureArt(new File(['c'], 'c.mp3'), sha(3));
    await vi.waitFor(() => expect(seen.at(-1)).toEqual([sha(1), sha(3)]));
    stop();
  });

  it('a file with no picture adds nothing, and nobody watching means nothing early', async () => {
    const seen: (readonly string[])[] = [];
    const stop = watchArrivingCovers((shas) => seen.push(shas));
    captureArt(new File(['x'], 'bare.mp3'), sha(4));
    await settle();
    await settle();
    expect(seen.at(-1)).toEqual([]);
    stop();
    vi.setSystemTime(Date.now() + PREVIEW_GAP_MS);
    captureArt(new File(['y'], 'y.mp3'), sha(5));
    await settle();
    expect(made.put).toEqual([]);
  });

  it('off, makes nothing early', async () => {
    setFlags({ 'cloud.connect_covers': false });
    const seen: (readonly string[])[] = [];
    const stop = watchArrivingCovers((shas) => seen.push(shas));
    captureArt(new File(['a'], 'a.mp3'), sha(6));
    await settle();
    expect(made.put).toEqual([]);
    stop();
  });
});
