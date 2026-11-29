import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { Api } from './api';
import { MusicStorageSection, STORAGE_CHOICES, SWITCH_WORDS } from './MusicStorageSettings';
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
    expect(api).toHaveBeenCalledWith('/assets?limit=200', undefined, 'ws-1');
    expect(api).toHaveBeenCalledWith('/local-media/songs?limit=100', undefined, 'ws-1');
    expect(container.querySelector('.boxed, .stack')).toBeNull();
    expect(screen.getByText('2 songs in your cloud library have not been checked on this device yet.')).toBeInTheDocument();
  });

  it('reports each saved song under its own catalogue id, never its place in the list', async () => {
    const bytes = new Uint8Array([1, 2, 3]).buffer;
    const digest = await crypto.subtle.digest('SHA-256', bytes);
    const sha = Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
    const written: string[] = [];
    const folder = {
      values: async function* values() { /* an empty folder */ },
      getFileHandle: async (name: string) => ({ createWritable: async () => ({ write: async () => { written.push(name); }, close: async () => undefined }) }),
    };
    vi.stubGlobal('showDirectoryPicker', vi.fn(async () => folder));
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, arrayBuffer: async () => bytes })));
    const reported: unknown[] = [];
    const api = vi.fn(async (path: string, init?: RequestInit) => {
      if (path.endsWith('/playback-url')) return { url: 'https://files.example/one' };
      if (path === '/account/music-storage/migration/item') { reported.push(JSON.parse(String(init?.body))); return { migration: {} }; }
      throw new Error(`unexpected ${path}`);
    });
    try {
      render(<RestoreCloudLibrary api={api as unknown as Api} workspaceId="ws-1" modeRevision={3} assets={[
        // the catalogue calls this song 812; it is first in the list, which is not its id
        { assetId: 'a1', songId: 812, fileName: 'One.flac', sha256: sha, size: 3 },
        // an upload that is no catalogue song: saved all the same, with nothing to report
        { assetId: 'a2', songId: null, fileName: 'Two.flac', sha256: sha.toUpperCase(), size: 3 },
      ]} />);
      await userEvent.click(screen.getByRole('button', { name: 'Choose a folder for 2 songs' }));
      await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('2 of 2 songs checked on this device'));
      expect(reported).toEqual([{ mode_revision: 3, song_id: 812, state: 'verified', asset_id: 'a1' }]);
      expect(written).toEqual(['One.flac', 'Two.flac']);
      expect(screen.queryByRole('alert')).toBeNull();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('a browser that cannot save into a folder is pointed at Download a copy, not at a dead button', () => {
    render(<RestoreCloudLibrary api={vi.fn() as unknown as Api} workspaceId="ws-1" modeRevision={3} assets={[{ assetId: 'a1', songId: 1, fileName: 'One.flac', sha256: 'aa', size: 3 }]} />);
    expect(screen.queryByRole('button', { name: /Choose a folder/ })).toBeNull();
    expect(screen.getByText(/Use Download a copy above/)).toBeInTheDocument();
  });
});
