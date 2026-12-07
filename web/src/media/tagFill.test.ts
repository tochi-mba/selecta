import { describe, expect, it, vi } from 'vitest';
import type { FileFacts } from './folderCheck';
import type { MediaStore, StoredSong } from './store';
import { fillTags, fillTagsFromFile, waitingForTags } from './tagFill';
import { TAGS_READ } from './tags';

vi.mock('./tags', async (real) => ({
  ...(await real<typeof import('./tags')>()),
  readFileTags: vi.fn(async (file: File) => (file.name === 'dnb.mp3' ? { title: 'T', genre: 'Drum & Bass', year: 2001 } : { title: 'Plain' })),
}));

const song = (songId: number, path: string, extra: Partial<StoredSong> = {}): StoredSong => ({
  songId,
  identity: { content_sha256: String(songId).padStart(64, '0'), title: `Song ${songId}`, artist: 'Artist' },
  ref: { kind: 'repick', name: path, size: 1 },
  importedAt: 0,
  sources: [{ folderId: 'f1', path, size: 10, modified: 5 }],
  ...extra,
} as StoredSong);
const fact = (path: string, size = 10, modified = 5): FileFacts => ({
  path, size, modified, handle: { kind: 'file', name: path, getFile: async () => new File(['x'], path) },
} as unknown as FileFacts);

describe('genre and year for songs sent before they were read', () => {
  it('picks this folder\'s unchanged songs that an older reader read', () => {
    const songs = [song(1, 'a.mp3'), song(2, 'b.mp3', { tagsRead: TAGS_READ }), song(3, 'c.mp3'), song(4, 'gone.mp3')];
    const found = waitingForTags(songs, 'f1', [fact('a.mp3'), fact('b.mp3'), fact('c.mp3', 99)]);
    // b was read already, c changed since (the importer's to read), gone is not in the folder now
    expect(found.map(({ song: one }) => one.songId)).toEqual([1]);
  });

  it('sends fill-only registrations with what the tags say, and marks every song it read', async () => {
    const rows = new Map([[1, song(1, 'dnb.mp3')], [2, song(2, 'plain.mp3')]]);
    const store = {
      all: async () => [...rows.values()],
      get: async (id: number) => rows.get(id) ?? null,
      put: async (row: StoredSong) => { rows.set(row.songId, row); },
    } as unknown as MediaStore;
    const request = vi.fn(async () => ({ songs: [] }));
    const read = await fillTags(request as never, store, 'f1', [fact('dnb.mp3'), fact('plain.mp3')]);
    expect(read).toBe(2);
    expect(request).toHaveBeenCalledTimes(1);
    const [path, init] = request.mock.calls[0] as unknown as [string, { body: string }];
    expect(path).toBe('/api/local-media/songs');
    expect(JSON.parse(init.body)).toEqual({ songs: [{ content_sha256: song(1, '').identity.content_sha256, title: 'Song 1', artist: 'Artist', genre: 'Drum & Bass', release_year: 2001, fill_only: true }] });
    expect([...rows.values()].every((row) => row.tagsRead === TAGS_READ)).toBe(true);
  });

  it('marks nothing when the account could not be told, so the next check tries again', async () => {
    const rows = new Map([[1, song(1, 'dnb.mp3')]]);
    const store = { all: async () => [...rows.values()], get: async (id: number) => rows.get(id) ?? null, put: vi.fn() } as unknown as MediaStore;
    const request = vi.fn(async () => { throw new Error('offline'); });
    expect(await fillTags(request as never, store, 'f1', [fact('dnb.mp3')])).toBe(0);
    expect(store.put).not.toHaveBeenCalled();
  });
});

describe('genre and year of a loose file, read when it plays (a8fa)', () => {
  const storeOf = (rows: Map<number, StoredSong>) => ({
    get: async (id: number) => rows.get(id) ?? null,
    put: async (row: StoredSong) => { rows.set(row.songId, row); },
  } as unknown as MediaStore);

  it('reads the open file once and sends what it carries, fill-only', async () => {
    const rows = new Map([[7, song(7, 'dnb.mp3', { sources: [] })]]);
    const request = vi.fn(async () => ({ songs: [] }));
    expect(await fillTagsFromFile(request as never, storeOf(rows), 7, new File(['x'], 'dnb.mp3'))).toBe(true);
    const [, init] = request.mock.calls[0] as unknown as [string, { body: string }];
    expect(JSON.parse(init.body).songs[0]).toMatchObject({ genre: 'Drum & Bass', release_year: 2001, fill_only: true });
    expect(rows.get(7)?.tagsRead).toBe(TAGS_READ);
    // read now: its next play asks nothing
    expect(await fillTagsFromFile(request as never, storeOf(rows), 7, new File(['x'], 'dnb.mp3'))).toBe(false);
    expect(request).toHaveBeenCalledTimes(1);
  });

  it('marks a file with no genre or year read without telling the account, and keeps a failed send for next time', async () => {
    const rows = new Map([[1, song(1, 'plain.mp3')], [2, song(2, 'dnb.mp3')]]);
    const request = vi.fn(async () => { throw new Error('offline'); });
    expect(await fillTagsFromFile(request as never, storeOf(rows), 1, new File(['x'], 'plain.mp3'))).toBe(true);
    expect(request).not.toHaveBeenCalled();
    expect(await fillTagsFromFile(request as never, storeOf(rows), 2, new File(['x'], 'dnb.mp3'))).toBe(false);
    expect(rows.get(2)?.tagsRead).toBeUndefined();
  });
});
