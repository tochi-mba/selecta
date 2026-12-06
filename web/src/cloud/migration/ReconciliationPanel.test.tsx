import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { CloudLibraryAsset, LocalSong, reconcile, ReconciliationPanel } from './ReconciliationPanel';

const A = 'a'.repeat(64);
const B = 'b'.repeat(64);
const C = 'c'.repeat(64);

const assets: CloudLibraryAsset[] = [
  { id: 'as-1', name: 'Track One.mp3', sha256: A.toUpperCase() },
  { id: 'as-2', name: 'Night Drive.flac', sha256: B },
  { id: 'as-3', name: 'Mystery.wav', sha256: null },
  { id: 'as-4', name: 'Elsewhere.mp3', sha256: 'd'.repeat(64) },
];
const songs: LocalSong[] = [
  { id: 1, content_sha256: A, title: 'Track One', artist: 'Someone' },
  { id: 2, content_sha256: C, title: 'Night Drive', artist: 'Someone' },
  { id: 3, content_sha256: 'e'.repeat(64), title: 'Only Local', artist: 'Another' },
];

describe('reconcile (BF-0465-02)', () => {
  it('matches by content hash only, and explains every unmatched row', () => {
    const rows = reconcile(assets, songs);
    const by = (id: string) => rows.find((row) => row.kind !== 'device_only' && row.asset.id === id)!;
    expect(by('as-1')).toMatchObject({ kind: 'matched', song: { id: 1 } });
    // same title, different audio: never merged, and the reason says why
    expect(by('as-2')).toMatchObject({ kind: 'hosted_only' });
    expect(by('as-2').reason).toMatch(/audio is different/);
    expect(by('as-3').reason).toMatch(/no fingerprint/);
    expect(by('as-4').reason).toMatch(/Not on a device yet/);
    expect(rows.filter((row) => row.kind === 'device_only').map((row) => row.kind === 'device_only' && row.song.id)).toEqual([2, 3]);
  });

  it('tells an upload made from a device song apart by the song it names (T-20261126-761a)', () => {
    const F = 'f'.repeat(64);
    const rows = reconcile(
      [
        // uploaded from a device that still lists it, under another of the song's hashes
        { id: 'up-1', name: 'Call on Me.mp3', sha256: '1'.repeat(64), from_device_song: 10 },
        // uploaded from a device, and no device lists it now
        { id: 'up-2', name: 'Free Mind.mp3', sha256: F, from_device_song: 11 },
        // added with Add music, and a device imported the same file
        { id: 'up-3', name: 'Essence.mp3', sha256: A, from_device_song: null },
        // added with Add music: the catalogue's song for it is on no device
        { id: 'up-4', name: 'Ojuelegba.mp3', sha256: B },
      ],
      [
        { id: 10, content_sha256: C, title: 'Call on Me', artist: 'Adekunle Gold', available_on: 1 },
        { id: 11, content_sha256: F, title: 'Free Mind', artist: 'Tems', available_on: 0 },
        { id: 12, content_sha256: A, title: 'Essence', artist: 'Wizkid', available_on: 2 },
        { id: 13, content_sha256: B, title: 'Ojuelegba', artist: 'Wizkid', available_on: 0 },
      ],
    );
    expect(rows.map((row) => [row.kind, row.kind === 'device_only' ? row.song.id : row.asset.id])).toEqual([
      ['both', 'up-1'], ['cloud_only', 'up-2'], ['matched', 'up-3'], ['hosted_only', 'up-4'],
    ]);
    expect(rows[0].reason).toMatch(/^Uploaded from your device: one song, in your cloud library and on your device\./);
    expect(rows[1].reason).toMatch(/^Uploaded from your device, and now played from your cloud library only\./);
    expect(rows[2].reason).toMatch(/matched by its contents/);
    expect(rows[3].reason).toMatch(/Not on a device yet/);
    // an upload naming a song the catalogue no longer lists is matched by its contents
    const [gone] = reconcile([{ id: 'up-5', name: 'Essence.mp3', sha256: A, from_device_song: 99 }], [{ id: 12, content_sha256: A, title: 'Essence', artist: 'Wizkid', available_on: 1 }]);
    expect(gone.kind).toBe('matched');
  });
});

describe('ReconciliationPanel', () => {
  function server() {
    const calls: { path: string; method: string }[] = [];
    const request = vi.fn(async (path: string, init?: RequestInit) => {
      calls.push({ path, method: (init?.method ?? 'GET').toUpperCase() });
      if (path.startsWith('/assets')) {
        return path.includes('cursor=') ? { assets: assets.slice(2), next_cursor: null } : { assets: assets.slice(0, 2), next_cursor: 'page-2' };
      }
      if (path.startsWith('/local-media/songs')) {
        return path.includes('after=') ? { songs: songs.slice(2) } : { songs: songs.slice(0, 2), next: 2 };
      }
      throw new Error(`unexpected ${path}`);
    });
    return { calls, request: request as unknown as <T>(path: string, init?: RequestInit) => Promise<T> };
  }

  it('waits for explicit click before reading, then lists matched and unmatched across every page, with reasons', async () => {
    const { calls, request } = server();
    render(<ReconciliationPanel request={request} />);
    expect(calls).toHaveLength(0);
    await userEvent.click(screen.getByRole('button', { name: 'Compare my libraries' }));
    expect(await screen.findByText('1 matched · 3 only in your cloud library · 2 only on your devices')).toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: 'Matched' })).getByText('Track One.mp3')).toBeInTheDocument();
    const hosted = screen.getByRole('region', { name: 'Only in your cloud library' });
    expect(hosted).toHaveTextContent('Night Drive.flac');
    expect(hosted).toHaveTextContent('no fingerprint');
    expect(screen.getByRole('region', { name: 'Only on your devices' })).toHaveTextContent('Only Local');
  });

  it('only ever reads: no delete, no upload, no write of any kind', async () => {
    const { calls, request } = server();
    render(<ReconciliationPanel request={request} />);
    await userEvent.click(screen.getByRole('button', { name: 'Compare my libraries' }));
    await screen.findByText(/1 matched/);
    await userEvent.click(screen.getByRole('button', { name: 'Check again' }));
    await screen.findByText(/1 matched/);
    expect(calls.length).toBeGreaterThan(0);
    expect(calls.every((call) => call.method === 'GET')).toBe(true);
    expect(calls.every((call) => call.path.startsWith('/assets') || call.path.startsWith('/local-media/songs'))).toBe(true);
    expect(calls.some((call) => /upload|delete|purge/i.test(call.path))).toBe(false);
  });

  it('names songs uploaded from a device: in both places, or played from the cloud library only', async () => {
    const F = 'f'.repeat(64);
    const request = vi.fn(async (path: string) => {
      if (path.startsWith('/assets')) {
        return { assets: [
          { id: 'up-1', name: 'Call on Me.mp3', sha256: C, from_device_song: 10 },
          { id: 'up-2', name: 'Free Mind.mp3', sha256: F, from_device_song: 11 },
        ], next_cursor: null };
      }
      return { songs: [
        { id: 10, content_sha256: C, title: 'Call on Me', artist: 'Adekunle Gold', available_on: 1 },
        { id: 11, content_sha256: F, title: 'Free Mind', artist: 'Tems', available_on: 0 },
      ] };
    }) as unknown as <T>(path: string, init?: RequestInit) => Promise<T>;
    render(<ReconciliationPanel request={request} />);
    await userEvent.click(screen.getByRole('button', { name: 'Compare my libraries' }));
    expect(await screen.findByText('1 in both places · 0 matched · 1 played from your cloud library only · 0 only in your cloud library · 0 only on your devices')).toBeInTheDocument();
    const both = screen.getByRole('region', { name: 'In both places' });
    expect(both).toHaveTextContent('Call on Me.mp3');
    expect(both).toHaveTextContent('On your device as Call on Me · Adekunle Gold.');
    const cloud = screen.getByRole('region', { name: 'Played from your cloud library only' });
    expect(cloud).toHaveTextContent('Free Mind.mp3');
    expect(cloud).toHaveTextContent('From your cloud library');
    // neither is called Matched on your device
    expect(screen.queryByRole('region', { name: 'Matched' })).toBeNull();
    expect(screen.queryByText(/same audio is on your device/)).toBeNull();
  });

  it('says plainly when it cannot load, and changes nothing', async () => {
    const request = vi.fn(async () => { throw new Error('offline'); }) as unknown as <T>(path: string, init?: RequestInit) => Promise<T>;
    render(<ReconciliationPanel request={request} />);
    await userEvent.click(screen.getByRole('button', { name: 'Compare my libraries' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Nothing was changed.');
  });

  it('warns when the hosted catalogue reaches the 10,000-item safety limit', async () => {
    const calls = vi.fn(async (path: string) => {
      if (path.startsWith('/assets')) {
        const page = path.includes('cursor=') ? Number(new URLSearchParams(path.split('?')[1]).get('cursor')) : 0;
        return { assets: [], next_cursor: String(page + 1) };
      }
      return { songs: [] };
    });
    const request = calls as unknown as <T>(path: string, init?: RequestInit) => Promise<T>;

    render(<ReconciliationPanel request={request} />);
    await userEvent.click(screen.getByRole('button', { name: 'Compare my libraries' }));

    expect(await screen.findByText(/10,000-item safety limit/)).toBeInTheDocument();
    expect(calls.mock.calls.filter(([path]) => path.startsWith('/assets'))).toHaveLength(100);
    expect(await screen.findByText(/partial report cannot confirm that the full libraries have no matches/i)).toBeInTheDocument();
    // one status says it once (L6), inside the styled partial block
    expect(screen.getAllByRole('status')).toHaveLength(1);
    expect(screen.getByRole('status').closest('.cloud-reconcile-partial')).not.toBeNull();
  });

  it('warns when the device catalogue reaches the 10,000-item safety limit', async () => {
    const calls = vi.fn(async (path: string) => {
      if (path.startsWith('/assets')) return { assets: [] };
      const after = path.includes('after=') ? Number(new URLSearchParams(path.split('?')[1]).get('after')) : 0;
      return { songs: [], next: after + 1 };
    });
    const request = calls as unknown as <T>(path: string, init?: RequestInit) => Promise<T>;

    render(<ReconciliationPanel request={request} />);
    await userEvent.click(screen.getByRole('button', { name: 'Compare my libraries' }));

    expect(await screen.findByText(/10,000-item safety limit/)).toBeInTheDocument();
    expect(calls.mock.calls.filter(([path]) => path.startsWith('/local-media/songs'))).toHaveLength(100);
    expect(await screen.findByText(/partial report cannot confirm that the full libraries have no matches/i)).toBeInTheDocument();
    // one status says it once (L6), inside the styled partial block
    expect(screen.getAllByRole('status')).toHaveLength(1);
    expect(screen.getByRole('status').closest('.cloud-reconcile-partial')).not.toBeNull();
  });
});
