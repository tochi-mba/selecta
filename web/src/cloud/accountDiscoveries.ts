import type { Request } from '../api';
import { flagListed } from '../flags';
import { accountMeasured, type Measured } from './accountFacts';
import type { AccountProgress, BrowserDiscovery, ChordAudition, DiscoverySong } from './deviceMusicDiscoveries';

/** Harmonic matches the account finds (T-20261126-9a31; docs/engineering/engine-store-discovery.md).
 *
 * The account's harmonic discovery is the Desktop's chord-sequence sweep over stored song facts.
 *
 * With `cloud.harmonic_matches` on, the server sweeps everything the account has measured, the
 * cloud studio's songs from the cloud library and the songs a device measured
 * (`POST /api/harmonic-matches/sweep`, a few seconds a call): Harmonic matches asks for another
 * call while it is open and songs are left (`catchUp`), and says how far it has got (`progress`).
 * A pair is listed when both songs play from this browser, from this device or from the cloud
 * library, and hearing it plays the chords SelectaDJ read (`hear`, harmonicAudition.ts).
 *
 * With it off, as before: the sweep is called in spare time over songs this device measured and
 * plays (`sweepSoon`): one call at a time, at most one every `SWEEP_GAP_MS` (the server allows 6
 * a minute), each naming at most `SWEEP_SONGS` of them, in blocks of half that, every pair of
 * blocks in turn; the server skips a pair it compared already, so a reload picks up where it was.
 *
 * Either way what it found (`GET /api/discoveries`) joins the browser's own pairs, and a Yes or No
 * goes to the account (`POST /api/discoveries/{id}/review`). Sent: catalogue song ids and a
 * verdict, never audio or paths. */

/** The server's own bound on songs a sweep call names (`discovery_routes.MOST_SONGS`). */
export const SWEEP_SONGS = 40;
/** Pairs one sweep call compares at most (`discovery_routes.MOST_PAIRS`). */
const SWEEP_PAIRS = 200;
/** At most one sweep call this often: under the server's 6 a minute. */
export const SWEEP_GAP_MS = 15_000;
/** Account pair ids are moved past the browser's own (32-bit) ones, so the two never meet. */
export const ACCOUNT_BASE = 2 ** 32;

/** The account's own sweep over everything it measured (`cloud.harmonic_matches`). */
export const harmonicMatchesOn = (): boolean =>
  flagListed('cloud.harmonic_matches') && flagListed('cloud.brain') && flagListed('discover.harmonic');

/** The account's sweep runs in SelectaDJ's background maintenance (`cloud.harmonic_background`):
 * the page only reads how far it has got and never asks for a sweep call. */
export const harmonicBackgroundOn = (): boolean => harmonicMatchesOn() && flagListed('cloud.harmonic_background');

/** The account's planner follows the answers on chord matches (`cloud.harmonic_answers_shape_mixes`,
 * src/selecta/planner_core/chord_answers.py): the page says what an answer does. */
export const answersShapeMixesOn = (): boolean => harmonicMatchesOn() && flagListed('cloud.harmonic_answers_shape_mixes');

/** A chord match with a song held only on another device is listed to answer, with the device
 * named and Hear off (`cloud.harmonic_elsewhere`, T-20261130-14fb). */
const harmonicElsewhereOn = (): boolean => harmonicMatchesOn() && flagListed('cloud.harmonic_elsewhere');

export const accountDiscoveriesOn = (): boolean =>
  flagListed('cloud.brain') && flagListed('discover.harmonic') && (flagListed('cloud.device_analysis') || harmonicMatchesOn());

type AccountRow = {
  id: number; song_a: number; song_b: number; title_a: string; title_b: string; artist_a: string; artist_b: string;
  status: string; score: number;
  payload: {
    a_at?: number; a_end?: number; b_at?: number; b_end?: number; bars?: number; transpose?: number; similarity?: number;
    camelot_a?: string; camelot_b?: string; bpm_a?: number; bpm_b?: number;
  };
};

export type AccountDiscoveries = {
  /** The account's pairs whose songs both play from this browser, in the browser's shape. */
  list: (songs: readonly DiscoverySong[]) => Promise<BrowserDiscovery[]>;
  /** A Yes, No or Not yet for one of them. */
  review: (id: number, verdict: string) => Promise<{ id: number; status: string }>;
  /** Ask for one more sweep call if one is due; never waits for it (`cloud.harmonic_matches` off). */
  sweepSoon: (songs: readonly DiscoverySong[]) => void;
  /** One call of the account's own sweep (`cloud.harmonic_matches`), with how far it has got. */
  catchUp: () => Promise<AccountProgress | null>;
  /** How far the account's own sweep has got, without comparing anything; null with it off. */
  progress: () => Promise<AccountProgress | null>;
  /** What hearing one of the account's pairs plays (`cloud.harmonic_matches`). */
  hear: (id: number) => Promise<ChordAudition>;
  /** Whether an id is one of the account's. */
  owns: (id: number) => boolean;
};

const keyOf = (measured: Measured | undefined) => measured?.override_camelot ?? measured?.camelot ?? '';
const bpmOf = (measured: Measured | undefined) => measured?.override_bpm ?? measured?.bpm ?? undefined;

export function accountDiscoveries(request: Request, workspaceId: string, now: () => number = Date.now): AccountDiscoveries {
  let busy = false;
  let lastAt = -Infinity;
  // which pair of blocks the next call compares, and the song list it was made for
  let cursor = { block: 0, other: 0, signature: '' };
  const sweepSoon = (songs: readonly DiscoverySong[]) => {
    if (harmonicMatchesOn() || busy || now() - lastAt < SWEEP_GAP_MS || !accountDiscoveriesOn()) return;
    busy = true;
    lastAt = now();
    void (async () => {
      try {
        const measured = await accountMeasured(request, workspaceId);
        const ids = songs.filter((song) => song.playable && measured.has(song.id)).map((song) => song.id).sort((a, b) => a - b);
        if (ids.length < 2) return;
        const size = SWEEP_SONGS / 2;
        const blocks = Math.ceil(ids.length / size);
        const signature = ids.join(',');
        if (cursor.signature !== signature) cursor = { block: 0, other: 0, signature };
        const named = [...new Set([...ids.slice(cursor.block * size, (cursor.block + 1) * size), ...ids.slice(cursor.other * size, (cursor.other + 1) * size)])];
        if (named.length < 2) {
          cursor = next(cursor, blocks);
          return;
        }
        const answer = await request<{ remaining?: number }>('/discoveries/sweep', { method: 'POST', body: JSON.stringify({ song_ids: named, pair_limit: SWEEP_PAIRS }) });
        // this pair of blocks is done once nothing is left in it; then the next, round again
        if (!answer?.remaining) cursor = next(cursor, blocks);
      } catch {
        // offline, refused or busy: the next turn asks again
      } finally {
        busy = false;
      }
    })();
  };
  // one sweep call at a time: a second press while one runs gets the last answer
  let catching: Promise<AccountProgress | null> | null = null;
  const catchUp = (): Promise<AccountProgress | null> => {
    if (!harmonicMatchesOn()) return Promise.resolve(null);
    // cloud.harmonic_background: compared in the background, so this only reads the progress
    if (harmonicBackgroundOn()) return request<AccountProgress>('/harmonic-matches/progress');
    catching ??= request<AccountProgress>('/harmonic-matches/sweep', { method: 'POST', body: '{}' })
      .finally(() => { catching = null; });
    return catching;
  };
  return {
    sweepSoon,
    catchUp,
    progress: async () => (harmonicMatchesOn() ? request<AccountProgress>('/harmonic-matches/progress') : null),
    hear: async (id) => ({ ...(await request<Omit<ChordAudition, 'kind'>>(`/harmonic-matches/${id - ACCOUNT_BASE}/hear`, { method: 'POST', body: '{}' })), kind: 'chords' }),
    owns: (id) => id > ACCOUNT_BASE,
    list: async (songs) => {
      if (!accountDiscoveriesOn()) return [];
      const whole = harmonicMatchesOn();
      const [rows, measured] = await Promise.all([request<AccountRow[]>('/discoveries?limit=40'), accountMeasured(request, workspaceId).catch(() => new Map<number, Measured>())]);
      // heard from the songs themselves: from this device, or (cloud.harmonic_matches) the cloud library
      const here = new Set(songs.filter((song) => song.playable || (whole && song.hearable)).map((song) => song.id));
      // cloud.harmonic_elsewhere: a song only another device holds still lists its pair, to answer
      const away = new Map(harmonicElsewhereOn()
        ? songs.filter((song) => !here.has(song.id) && song.heldElsewhere).map((song) => [song.id, song.heldElsewhere?.device ?? null] as const)
        : []);
      const listed = (id: number) => here.has(id) || away.has(id);
      return (Array.isArray(rows) ? rows : [])
        .filter((row) => listed(row.song_a) && listed(row.song_b) && row.payload && typeof row.payload.a_at === 'number')
        .map((row): BrowserDiscovery => ({
          ...(away.has(row.song_a) || away.has(row.song_b)
            ? {
              elsewhere: ([[row.song_a, row.title_a], [row.song_b, row.title_b]] as const)
                .filter(([id]) => away.has(id))
                .map(([id, title]) => ({ song: id, title, device: away.get(id) ?? null })),
            }
            : {}),
          id: ACCOUNT_BASE + row.id, song_a: row.song_a, song_b: row.song_b, title_a: row.title_a, title_b: row.title_b,
          artist_a: row.artist_a, artist_b: row.artist_b, score: row.score,
          status: row.status === 'approved' || row.status === 'rejected' ? row.status : 'new',
          payload: {
            a_at: row.payload.a_at ?? 0, a_end: row.payload.a_end ?? 0, b_at: row.payload.b_at ?? 0, b_end: row.payload.b_end ?? 0,
            bars: row.payload.bars ?? 0, transpose: row.payload.transpose ?? 0, method: 'chord_sequence_account',
            similarity: row.payload.similarity ?? row.score, edge_similarity: 0,
            key_a: '', key_b: '',
            camelot_a: keyOf(measured.get(row.song_a)) || row.payload.camelot_a || '',
            camelot_b: keyOf(measured.get(row.song_b)) || row.payload.camelot_b || '',
            bpm_a: bpmOf(measured.get(row.song_a)) ?? row.payload.bpm_a,
            bpm_b: bpmOf(measured.get(row.song_b)) ?? row.payload.bpm_b,
          },
        }));
    },
    review: async (id, verdict) => {
      const answer = await request<{ id: number; status: string }>(`/discoveries/${id - ACCOUNT_BASE}/review`, { method: 'POST', body: JSON.stringify({ verdict }) });
      return { id, status: answer?.status ?? verdict };
    },
  };
}

/** The next pair of blocks: each block with itself and every later one, then round again. */
function next(cursor: { block: number; other: number; signature: string }, blocks: number) {
  if (cursor.other + 1 < blocks) return { ...cursor, other: cursor.other + 1 };
  const block = cursor.block + 1 < blocks ? cursor.block + 1 : 0;
  return { ...cursor, block, other: block };
}
