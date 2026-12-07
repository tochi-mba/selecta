import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixItem } from '../api';
import type { NowState } from '../player';

// T-20261125-cb9d: a catalogue cover staff hide leaves the lock screen while its song still plays.

let listener: ((songId: number) => void) | null = null;
let known: { url: string; hue: number | null } | null | undefined;
const coverForSong = vi.fn();

vi.mock('../flags', () => ({ flagOn: (id: string) => id === 'library.art_lookup' }));
vi.mock('../media/artStore', () => ({ peekArtUrl: () => null }));
vi.mock('../media/coverLadder', () => ({ coverForSong: (id: number) => coverForSong(id) }));
vi.mock('../media/catalogArt', () => ({
  ANSWER_TTL_MS: 30 * 60_000,
  onCatalogCoverChange: (next: (songId: number) => void) => { listener = next; return () => { listener = null; }; },
  peekCatalogCover: () => known,
}));

const song: MixItem = { position: 0, song_id: 17, title: 'A real track', artist: 'Local artist', duration: 120, bpm: null, key: null, locked: false, seam: null };
const now = { phase: 'playing', position: 0, songTime: 32, duration: 120, inSeam: false, seamAt: null, notice: '', nextReady: true, lastSeamKey: null, volume: 1, muted: false } as NowState;

class FakeMetadata {
  title?: string; artist?: string; album?: string; artwork?: MediaImage[];
  constructor(init: MediaMetadataInit) { Object.assign(this, init); }
}

const fakeSession = () => ({ metadata: null, playbackState: 'none', setActionHandler: vi.fn(), setPositionState: vi.fn() } as unknown as MediaSession);

describe('the lock screen follows the catalogue while a song plays', () => {
  beforeEach(() => {
    vi.stubGlobal('MediaMetadata', FakeMetadata);
    coverForSong.mockResolvedValue({ src: '/catalog/art/a.jpg', hue: 10, catalog: true });
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

  it('drops a hidden catalogue cover at once, and reads an old answer again without a gap', async () => {
    const { syncMediaSession } = await import('./mediaSession');
    const session = fakeSession();
    syncMediaSession(session, now, song, 'Mix');
    await vi.waitFor(() => expect(session.metadata?.artwork?.[0]?.src).toBe('/catalog/art/a.jpg'));
    syncMediaSession(session, now, song, 'Mix');
    expect(session.metadata?.artwork?.[0]?.src).toBe('/catalog/art/a.jpg');

    // staff hid it: the catalogue now has no cover for the song
    known = null;
    listener?.(17);
    expect(session.metadata?.artwork).toBeUndefined();
    syncMediaSession(session, now, song, 'Mix');
    expect(session.metadata?.artwork).toBeUndefined();

    // a change for another song leaves this one alone
    known = { url: '/catalog/art/b.jpg', hue: 3 };
    listener?.(99);
    expect(session.metadata?.artwork).toBeUndefined();

    // half an hour on, the answer is read again; the cover shows until the new answer
    listener?.(17);
    expect(session.metadata?.artwork?.[0]?.src).toBe('/catalog/art/b.jpg');
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(Date.now() + 31 * 60_000);
    coverForSong.mockClear();
    coverForSong.mockResolvedValue(null);
    syncMediaSession(session, now, song, 'Mix');
    expect(coverForSong).toHaveBeenCalledWith(17);
    expect(session.metadata?.artwork?.[0]?.src).toBe('/catalog/art/b.jpg');
    await vi.waitFor(() => { syncMediaSession(session, now, song, 'Mix'); expect(session.metadata?.artwork).toBeUndefined(); });
  });
});
