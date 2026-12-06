import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Api } from './api';
import { ASSET_PAGE, MusicStorageSection, SONG_PAGE, STORAGE_CHOICES, SWITCH_WORDS } from './MusicStorageSettings';
import { migrationProgressLine, type StorageMigrationSummary } from './musicStorageMode';
import { RestoreCloudLibrary } from './RestoreCloudLibrary';

// The Music storage setting: each choice says what it keeps where, the one in use is marked,
// switching says what happens to the songs the account already has, and an account with no
// choice to make is shown no setting.

type Mode = 'device' | 'cloud';
const state = (mode: Mode, more: Record<string, unknown> = {}) => ({ mode, explicit_mode: mode, revision: mode === 'device' ? 1 : 2, can_use_cloud: true, cloud_active: mode === 'cloud', migration: null, ...more });

function server(start: Mode, more: Record<string, unknown> = {}) {
  let mode = start;
  const calls: string[] = [];
  const api = vi.fn(async (path: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? 'GET'} ${path}`);
    if (path === '/account/music-storage' && !init?.method) return state(mode, more);
    if (path === '/account/music-storage' && init?.method === 'PUT') {
      mode = (JSON.parse(String(init.body)) as { mode: Mode }).mode;
      return state(mode, more);
    }
    throw new Error(`unexpected ${path}`);
  });
  return { api: api as unknown as Api, calls };
}

describe('the Music storage setting', () => {
  it('is one Account card with a row for each choice, saying what it keeps where', async () => {
    const { api } = server('device');
    const { container } = render(<MusicStorageSection api={api} workspaceId="ws-1" />);
    const group = await screen.findByRole('group', { name: 'Where your music is kept' });
    expect(screen.getByRole('heading', { name: 'Music storage' })).toBeInTheDocument();
    expect(within(group).getByText('On this device')).toBeInTheDocument();
    expect(within(group).getByText(STORAGE_CHOICES.device.about)).toBeInTheDocument();
    expect(within(group).getByText('Cloud storage')).toBeInTheDocument();
    expect(within(group).getByText(STORAGE_CHOICES.cloud.about)).toBeInTheDocument();
    // the styles are Account's own: the card and its rows, never the bare classes it had
    expect(container.querySelector('section.acct-card')).not.toBeNull();
    expect(container.querySelectorAll('.acct-rows > .acct-row')).toHaveLength(2);
    expect(container.querySelector('.boxed, .row, .stack')).toBeNull();
  });

  it('marks the choice in use and offers the other, in the glossary’s words', async () => {
    const { api } = server('device');
    render(<MusicStorageSection api={api} workspaceId="ws-1" />);
    const group = await screen.findByRole('group', { name: 'Where your music is kept' });
    expect(group).toHaveAttribute('data-mode', 'device');
    expect(within(group).getByText('In use')).toBeInTheDocument();
    expect(within(group).getByRole('button', { name: 'Switch to Cloud storage' })).toBeEnabled();
    expect(within(group).queryByRole('button', { name: 'Switch to On this device' })).toBeNull();
    // a member never reads these
    expect(group.textContent).not.toMatch(/hosted|local-first|browser-first|object storage|assets|\bmode\b/i);
  });

  it('switching to Cloud storage needs no question, and says songs on devices stay where they are', async () => {
    const { api, calls } = server('device');
    const onModeChanged = vi.fn();
    render(<MusicStorageSection api={api} workspaceId="ws-1" onModeChanged={onModeChanged} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Switch to Cloud storage' }));
    await waitFor(() => expect(screen.getByRole('group', { name: 'Where your music is kept' })).toHaveAttribute('data-mode', 'cloud'));
    expect(calls).toContain('PUT /account/music-storage');
    expect(onModeChanged).toHaveBeenCalledTimes(1);
    expect(screen.getByText(SWITCH_WORDS.nowCloud)).toBeInTheDocument();
    expect(SWITCH_WORDS.nowCloud).toContain('Songs on your devices stay where they are');
    expect(screen.getByRole('button', { name: 'Switch to On this device' })).toBeInTheDocument();
  });

  it('switching to On this device asks first, and says what happens to songs already uploaded', async () => {
    const { api, calls } = server('cloud');
    render(<MusicStorageSection api={api} workspaceId="ws-1" />);
    await userEvent.click(await screen.findByRole('button', { name: 'Switch to On this device' }));
    const dialog = await screen.findByRole('alertdialog', { name: SWITCH_WORDS.toDeviceTitle });
    expect(dialog).toHaveTextContent('Songs already in your cloud library stay there and keep playing');
    expect(dialog).toHaveTextContent('Nothing is deleted.');
    expect(dialog).toHaveTextContent('any upload still running is cancelled');
    // nothing was sent yet, and keeping Cloud storage sends nothing
    expect(calls).not.toContain('PUT /account/music-storage');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Keep Cloud storage' }));
    expect(calls).not.toContain('PUT /account/music-storage');
    expect(screen.getByRole('group', { name: 'Where your music is kept' })).toHaveAttribute('data-mode', 'cloud');
    // asked again and agreed to
    await userEvent.click(screen.getByRole('button', { name: 'Switch to On this device' }));
    await userEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Switch to On this device' }));
    await waitFor(() => expect(screen.getByRole('group', { name: 'Where your music is kept' })).toHaveAttribute('data-mode', 'device'));
    expect(screen.getByText(SWITCH_WORDS.nowDevice)).toBeInTheDocument();
  });

  it('an account that cannot use Cloud storage is shown no setting: there is no choice to make', async () => {
    const { api, calls } = server('device', { can_use_cloud: false });
    const { container } = render(<MusicStorageSection api={api} workspaceId="ws-1" />);
    await waitFor(() => expect(calls).toContain('GET /account/music-storage'));
    // let the answer land before looking at what was drawn
    await new Promise((done) => setTimeout(done, 0));
    expect(screen.queryByRole('heading', { name: 'Music storage' })).toBeNull();
    expect(screen.queryByRole('button', { name: /Cloud storage/ })).toBeNull();
    expect(container.textContent).toBe('');
  });

  it('a refusal is said in the card, and the choice in use stays as it was', async () => {
    const api = vi.fn(async (path: string, init?: RequestInit) => {
      if (init?.method === 'PUT') throw new Error('Cloud storage isn’t on for this account.');
      if (path === '/account/music-storage') return state('device');
      throw new Error(`unexpected ${path}`);
    });
    render(<MusicStorageSection api={api as unknown as Api} workspaceId="ws-1" />);
    await userEvent.click(await screen.findByRole('button', { name: 'Switch to Cloud storage' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Cloud storage isn’t on for this account.');
    expect(screen.getByRole('group', { name: 'Where your music is kept' })).toHaveAttribute('data-mode', 'device');
  });
});

describe('what is said of a switch that is still being carried out', () => {
  const migration = (more: Partial<StorageMigrationSummary>): StorageMigrationSummary => ({
    id: 'm1', mode_revision: 3, target_mode: 'device', status: 'active', total: 10, verified: 4, pending: 6, in_progress: 0, waiting_device: 0, failed: 0, ...more,
  });

  it('counts the songs in the cloud library still to be checked on this device', () => {
    expect(migrationProgressLine(migration({}))).toBe('6 songs in your cloud library have not been checked on this device yet.');
    expect(migrationProgressLine(migration({ verified: 9 }))).toBe('1 song in your cloud library has not been checked on this device yet.');
  });

  it('says nothing once every song is checked, or the switch is done', () => {
    expect(migrationProgressLine(migration({ verified: 10 }))).toBeNull();
    expect(migrationProgressLine(migration({ status: 'completed' }))).toBeNull();
    expect(migrationProgressLine(null)).toBeNull();
  });

  it('says nothing for a switch to Cloud storage, whose count no upload ever moves', () => {
    // it read "0 of 10 songs ready in Cloud" for good: switching uploads nothing by itself
    expect(migrationProgressLine(migration({ target_mode: 'cloud', verified: 0 }))).toBeNull();
  });
});

describe('saving the cloud library to this device', () => {
  const restoringState = { mode: 'device', explicit_mode: 'device', revision: 3, can_use_cloud: true, cloud_active: false, migration: { id: 'm1', mode_revision: 3, target_mode: 'device', status: 'active', total: 2, verified: 0, pending: 2, in_progress: 0, waiting_device: 0, failed: 0 } };
  const assets = [
    { id: 'a1', name: 'Track One.flac', size: 3, sha256: 'ABC123', format: 'flac', duration_seconds: 180, sample_rate: 44100, channels: 2, created_at: 1 },
    { id: 'a2', name: 'Track Two.wav', size: 3, sha256: 'def456', format: 'wav', duration_seconds: 210, sample_rate: 44100, channels: 2, created_at: 2 },
  ];

  it('reads the uploads and the catalogue, and is drawn as an Account card', async () => {
    const api = vi.fn(async (path: string) => {
      if (path === '/account/music-storage') return restoringState;
      if (path.startsWith('/local-media/songs')) return { songs: [{ id: 41, content_sha256: 'abc123' }, { id: 57, content_sha256: 'def456' }] };
      if (path.startsWith('/assets?')) return { assets, next_cursor: null };
      throw new Error(`unexpected ${path}`);
    });
    const { container } = render(<MusicStorageSection api={api as unknown as Api} workspaceId="ws-1" />);
    expect(await screen.findByRole('heading', { name: 'Save your cloud library to this device' })).toBeInTheDocument();
    // the most each route takes: a bigger page is refused by the server (T-20261129-744e)
    expect(api).toHaveBeenCalledWith(`/assets?limit=${ASSET_PAGE}`, undefined, 'ws-1');
    expect(api).toHaveBeenCalledWith(`/local-media/songs?limit=${SONG_PAGE}`, undefined, 'ws-1');
    expect([ASSET_PAGE, SONG_PAGE]).toEqual([100, 1000]);
    expect(container.querySelector('.boxed, .stack')).toBeNull();
    expect(screen.getByText('2 songs in your cloud library have not been checked on this device yet.')).toBeInTheDocument();
  });

  it('reads every upload, however many pages, and stops on a cursor seen before', async () => {
    let pages = 0;
    const api = vi.fn(async (path: string) => {
      if (path === '/account/music-storage') return restoringState;
      if (path.startsWith('/local-media/songs')) return { songs: [] };
      if (path.startsWith('/assets?')) {
        pages += 1;
        // 150 pages of one upload, then the same cursor again
        const asset = { ...assets[0], id: `a${pages}`, sha256: `${pages}`.padStart(8, '0') };
        return { assets: [asset], next_cursor: pages < 150 ? `page-${pages}` : 'page-149' };
      }
      throw new Error(`unexpected ${path}`);
    });
    vi.stubGlobal('showDirectoryPicker', vi.fn());
    try {
      render(<MusicStorageSection api={api as unknown as Api} workspaceId="ws-1" />);
      expect(await screen.findByRole('button', { name: 'Choose a folder for 152 songs' })).toBeInTheDocument();
      expect(pages).toBe(150);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('a browser that cannot save into a folder is pointed at Download a copy, not at a dead button', () => {
    render(<RestoreCloudLibrary api={vi.fn() as unknown as Api} workspaceId="ws-1" modeRevision={3} left={1} assets={[{ assetId: 'a1', songId: 1, fileName: 'One.flac', sha256: 'aa', size: 3 }]} />);
    expect(screen.queryByRole('button', { name: /Choose a folder/ })).toBeNull();
    expect(screen.getByText(/Use Download a copy above/)).toBeInTheDocument();
  });
});

// The run itself (T-20261129-744e): the account hands out the songs still to save a few at a
// time, the chosen folder (and the folders in it) is searched before anything is downloaded, and a
// download is read a piece at a time and checked before it is kept.

const ONE = new Uint8Array([1, 2, 3]);
const OTHER = new Uint8Array([9, 9, 9]);
type Bytes = Uint8Array<ArrayBuffer>;
const shaOf = async (bytes: Bytes) => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), (b) => b.toString(16).padStart(2, '0')).join('');

/** A folder in memory as File System Access gives one, `files` by path ("Old/One.flac").
 * `reads` counts each file's bytes being read; asking a file's size reads nothing. */
function folderOf(files: Record<string, Bytes> = {}) {
  const kept = new Map<string, Bytes>(Object.entries(files));
  const reads = new Map<string, number>();
  const calls: string[] = [];
  const fileAt = (path: string) => ({
    kind: 'file' as const,
    name: path.split('/').at(-1)!,
    getFile: async () => {
      const file = new Blob([kept.get(path) ?? new Uint8Array()]);
      const read = file.arrayBuffer.bind(file);
      Object.assign(file, { arrayBuffer: () => { reads.set(path, (reads.get(path) ?? 0) + 1); return read(); } });
      return file;
    },
    createWritable: async () => {
      const parts: Bytes[] = [];
      return {
        write: async (chunk: Bytes) => { parts.push(new Uint8Array(chunk)); },
        close: async () => { kept.set(path, new Uint8Array(await new Blob(parts).arrayBuffer())); calls.push(`keep ${path}`); },
        abort: async () => { calls.push(`abort ${path}`); },
      };
    },
  });
  const folderAt = (prefix: string): object => ({
    kind: 'directory' as const,
    name: prefix.split('/').filter(Boolean).at(-1) ?? '',
    values: async function* values() {
      const inner = new Set<string>();
      for (const path of [...kept.keys()]) {
        if (!path.startsWith(prefix)) continue;
        const [head, ...rest] = path.slice(prefix.length).split('/');
        if (!rest.length) yield fileAt(path);
        else if (!inner.has(head)) { inner.add(head); yield folderAt(`${prefix}${head}/`); }
      }
    },
    getFileHandle: async (name: string) => {
      if (!kept.has(`${prefix}${name}`)) kept.set(`${prefix}${name}`, new Uint8Array());
      return fileAt(`${prefix}${name}`);
    },
    removeEntry: async (name: string) => { kept.delete(`${prefix}${name}`); calls.push(`remove ${prefix}${name}`); },
  });
  return { root: folderAt(''), kept, reads, calls };
}

/** The account's side: `held` are the songs still to save, handed out as the lease asks; a song
 * put back ('pending') is handed out again. */
function accountOf(held: { song_id: number; asset_id: string | null }[], total = held.length) {
  let left = [...held];
  let verified = total - held.length;
  const told: Record<string, unknown>[] = [];
  const asked: string[] = [];
  const api = vi.fn(async (path: string, init?: RequestInit) => {
    asked.push(path);
    const body = init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : {};
    if (path === '/account/music-storage/migration/lease') {
      const out = left.slice(0, Number(body.limit));
      left = left.slice(out.length);
      return { items: out };
    }
    if (path === '/account/music-storage/migration/item') {
      told.push(body);
      if (body.state === 'verified') verified += 1;
      return { migration: { ...restoring.migration, total, verified, status: verified === total ? 'completed' : 'active' } };
    }
    if (path.endsWith('/playback-url')) return { url: `https://files.example/${path.split('/')[2]}` };
    if (path === '/account/music-storage') return { ...restoring, migration: { ...restoring.migration, total, verified } };
    throw new Error(`unexpected ${path}`);
  });
  return { api: api as unknown as Api, told, asked };
}
const restoring = { mode: 'device', explicit_mode: 'device', revision: 3, can_use_cloud: true, cloud_active: false, migration: { id: 'm1', mode_revision: 3, target_mode: 'device', status: 'active', total: 1, verified: 0, pending: 1, in_progress: 0, waiting_device: 0, failed: 0 } };

describe('a run saving the cloud library into a folder', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('saves each song the account holds for it and reports it under its catalogue id, with this device named', async () => {
    const sha = await shaOf(ONE);
    const folder = folderOf();
    vi.stubGlobal('showDirectoryPicker', vi.fn(async () => folder.root));
    // a download read as a stream, a piece at a time
    vi.stubGlobal('fetch', vi.fn(async () => new Response(ONE)));
    const { api, told } = accountOf([{ song_id: 812, asset_id: 'a1' }]);
    render(<RestoreCloudLibrary api={api} workspaceId="ws-1" modeRevision={3} left={1} assets={[
      // the catalogue calls this song 812; it is first in the list, which is not its id
      { assetId: 'a1', songId: 812, fileName: 'One.flac', sha256: sha, size: 3 },
      // an upload that is no catalogue song: saved all the same, with nothing to report
      { assetId: 'a2', songId: null, fileName: 'Two.flac', sha256: sha.toUpperCase(), size: 3 },
    ]} />);
    await userEvent.click(screen.getByRole('button', { name: 'Choose a folder for 2 songs' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('2 of 2 songs checked on this device (1 already there, not downloaded again)'));
    expect(told).toEqual([{ mode_revision: 3, song_id: 812, state: 'verified', device_id: expect.stringMatching(/^[A-Za-z0-9-]{8,64}$/), asset_id: 'a1' }]);
    // the same bytes under the second name were found in the folder the first one made
    expect(folder.calls).toEqual(['keep One.flac']);
    expect([...folder.kept.keys()]).toEqual(['One.flac']);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('finds a song already in a folder inside the chosen one without downloading it, and never reads a file of another size', async () => {
    const sha = await shaOf(ONE);
    const folder = folderOf({ 'Old/One.flac': ONE, 'notes.txt': new Uint8Array(10) });
    vi.stubGlobal('showDirectoryPicker', vi.fn(async () => folder.root));
    const fetched = vi.fn();
    vi.stubGlobal('fetch', fetched);
    const { api, told, asked } = accountOf([{ song_id: 7, asset_id: 'a1' }]);
    render(<RestoreCloudLibrary api={api} workspaceId="ws-1" modeRevision={3} left={1} assets={[{ assetId: 'a1', songId: 7, fileName: 'One.flac', sha256: sha, size: 3 }]} />);
    await userEvent.click(screen.getByRole('button', { name: 'Choose a folder for 1 song' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('1 of 1 song checked on this device (1 already there, not downloaded again)'));
    expect(told).toHaveLength(1);
    expect(fetched).not.toHaveBeenCalled();
    expect(asked.some((path) => path.endsWith('/playback-url'))).toBe(false);
    expect(folder.reads.get('Old/One.flac')).toBe(1);
    expect(folder.reads.get('notes.txt')).toBeUndefined();
  });

  it('keeps nothing of a download that is not the song, and puts the songs it held back', async () => {
    const sha = await shaOf(ONE);
    const folder = folderOf();
    vi.stubGlobal('showDirectoryPicker', vi.fn(async () => folder.root));
    // a browser whose download has no stream: read whole, checked the same
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, body: null, arrayBuffer: async () => OTHER.buffer })));
    const { api, told } = accountOf([{ song_id: 7, asset_id: 'a1' }, { song_id: 8, asset_id: 'a2' }]);
    render(<RestoreCloudLibrary api={api} workspaceId="ws-1" modeRevision={3} left={2} assets={[
      { assetId: 'a1', songId: 7, fileName: 'One.flac', sha256: sha, size: 3 },
      { assetId: 'a2', songId: 8, fileName: 'Two.flac', sha256: sha, size: 3 },
    ]} />);
    await userEvent.click(screen.getByRole('button', { name: 'Choose a folder for 2 songs' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('File verification failed for One.flac.');
    expect(folder.calls).toEqual(['abort One.flac', 'remove One.flac']);
    expect(folder.kept.size).toBe(0);
    // both songs this run held go back for any device to take
    expect(told.map((one) => [one.song_id, one.state])).toEqual([[7, 'pending'], [8, 'pending']]);
  });

  it('carries on from what the account says is left, and Account counts down with it', async () => {
    const sha = await shaOf(ONE);
    const folder = folderOf();
    vi.stubGlobal('showDirectoryPicker', vi.fn(async () => folder.root));
    vi.stubGlobal('fetch', vi.fn(async () => new Response(ONE)));
    // three songs, two already checked by an earlier run
    const { api, told } = accountOf([{ song_id: 9, asset_id: 'a3' }], 3);
    const section = vi.fn(async (path: string, init?: RequestInit, workspace?: string) => {
      if (path.startsWith('/local-media/songs')) return { songs: [{ id: 9, content_sha256: sha }] };
      if (path.startsWith('/assets?')) return { assets: [{ id: 'a3', name: 'Three.flac', size: 3, sha256: sha, format: 'flac', duration_seconds: 180, sample_rate: 44100, channels: 2, created_at: 1 }], next_cursor: null };
      return (api as unknown as (p: string, i?: RequestInit, w?: string) => Promise<unknown>)(path, init, workspace);
    });
    render(<MusicStorageSection api={section as unknown as Api} workspaceId="ws-1" />);
    expect(await screen.findByText('1 song in your cloud library has not been checked on this device yet.')).toBeInTheDocument();
    await userEvent.click(await screen.findByRole('button', { name: 'Choose a folder for 1 song' }));
    await waitFor(() => expect(screen.getByText('1 of 1 song checked on this device.')).toBeInTheDocument());
    expect(told).toEqual([expect.objectContaining({ song_id: 9, state: 'verified', asset_id: 'a3' })]);
    // every song is checked: Account no longer counts any, and the card keeps its last word
    expect(screen.queryByText(/has not been checked on this device yet/)).toBeNull();
    expect(screen.getByRole('heading', { name: 'Save your cloud library to this device' })).toBeInTheDocument();
  });

  it('says so when another device holds the songs still to save', async () => {
    const folder = folderOf();
    vi.stubGlobal('showDirectoryPicker', vi.fn(async () => folder.root));
    const { api } = accountOf([]);
    render(<RestoreCloudLibrary api={api} workspaceId="ws-1" modeRevision={3} left={2} assets={[]} />);
    await userEvent.click(screen.getByRole('button', { name: 'Choose a folder for 2 songs' }));
    expect(await screen.findByText(/^2 songs are being saved by another of your devices\./)).toBeInTheDocument();
  });
});
