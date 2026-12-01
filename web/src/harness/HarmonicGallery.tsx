// Make a Mix > Harmonic matches on its own (`/harness?page=harmonic&state=...`), for looking at
// every state without a server: an invented account and an invented API that answers from memory.
// Nothing is read from this device and nothing is sent anywhere. Built only with
// SELECTA_CLOUD_E2E=1, like the rest of the harness.
//
//   state   cloud | comparing | small | both | device | off
//   theme   light | dark (else the system's)
import { useMemo } from 'react';
import '../styles/tokens.css';
import '../styles/boot.css';
import '../style.css';
import '../styles/shell.css';
import '../styles/polish.css';
import '../styles/foundation.css';
import '../styles/cloud-ui.css';
import '../styles/cloud-shell.css';
import '../styles/icons.css';
import '../styles/depth.css';
import '../styles/typography.css';
import '../cloud/cloud.css';
import type { Request } from '../api';
import type { MusicHome } from '../copy';
import { ACCOUNT_BASE } from '../cloud/accountDiscoveries';
import { BrowserHarmonicMatches } from '../cloud/BrowserHarmonicMatches';
import type { AccountProgress, BrowserDiscovery, ProfileProgress } from '../cloud/deviceMusicDiscoveries';
import { setFlags } from '../flags';
import { RequestContext } from '../requestContext';

const params = new URLSearchParams(location.search);
const state = params.get('state') ?? 'cloud';
const theme = params.get('theme');
if (theme === 'light' || theme === 'dark') document.documentElement.dataset.theme = theme;

const chordPair = (id: number, a: [string, string], b: [string, string], transpose: number, keys: [string, string]): BrowserDiscovery => ({
  id: ACCOUNT_BASE + id, song_a: id * 10 + 1, song_b: id * 10 + 2, title_a: a[0], artist_a: a[1], title_b: b[0], artist_b: b[1], status: 'new',
  payload: { a_at: 61.2, a_end: 77.6, b_at: 92.4, b_end: 108.1, bars: 8, transpose, method: 'chord_sequence_account', similarity: 0.96, edge_similarity: 0, key_a: '', key_b: '', camelot_a: keys[0], camelot_b: keys[1], bpm_a: 99 + id, bpm_b: 101 + id },
  score: 0.96,
});
const keyPair = (id: number): BrowserDiscovery => ({
  id, song_a: id * 10 + 1, song_b: id * 10 + 2, title_a: 'Soso', artist_a: 'Omah Lay', title_b: 'Peru', artist_b: 'Fireboy DML', status: 'new',
  payload: { a_at: 180, a_end: 200, b_at: 0, b_end: 20, bars: 0, transpose: 0, method: 'whole_song_chroma_browser', similarity: 0.95, edge_similarity: 0.9, key_a: 'A minor', key_b: 'E minor', camelot_a: '8A', camelot_b: '9A' },
  score: 0.93,
});
const PAIRS = [
  chordPair(1, ['Last Last', 'Burna Boy'], ['Free Mind', 'Tems'], 3, ['8A', '11A']),
  chordPair(2, ['Essence', 'Wizkid'], ['Calm Down', 'Rema'], 0, ['9B', '9B']),
  { ...chordPair(3, ['Rush', 'Ayra Starr'], ['Water', 'Tyla'], 0, ['4A', '4A']), status: 'approved' as const },
];
const sweep = (more: Partial<AccountProgress>): AccountProgress => ({ songs: 750, swept: 750, unreadable: 0, measuring: 0, unmeasured: 0, found: 214, waiting: 211, ...more });

const STATES: Record<string, { home: MusicHome; whole: boolean; rows: BrowserDiscovery[]; progress: ProfileProgress }> = {
  cloud: { home: 'cloud_library', whole: true, rows: PAIRS, progress: { songs: 0, measured: 0, unreadable: 0, account: sweep({}) } },
  comparing: { home: 'cloud_library', whole: true, rows: [], progress: { songs: 0, measured: 0, unreadable: 0, account: sweep({ swept: 212, measuring: 38, found: 0, waiting: 0 }) } },
  small: { home: 'cloud_library', whole: true, rows: [], progress: { songs: 0, measured: 0, unreadable: 0, account: sweep({ songs: 1, swept: 1, found: 0, waiting: 0 }) } },
  both: { home: 'both', whole: true, rows: [...PAIRS.slice(0, 2), keyPair(9)], progress: { songs: 40, measured: 31, unreadable: 1, account: sweep({ songs: 790, swept: 600, unreadable: 2 }) } },
  device: { home: 'device', whole: true, rows: [keyPair(9), PAIRS[1]], progress: { songs: 120, measured: 120, unreadable: 0, account: sweep({ songs: 120, swept: 120, found: 9, waiting: 9 }) } },
  off: { home: 'device', whole: false, rows: [keyPair(9)], progress: { songs: 120, measured: 64, unreadable: 0 } },
};

export function HarmonicGallery() {
  const shown = STATES[state] ?? STATES.cloud;
  setFlags({ 'cloud.brain': true, 'discover.harmonic': true, 'cloud.browser_harmonic': true, 'cloud.harmonic_matches': shown.whole });
  const request = useMemo(() => (async (path: string) => {
    if (path.startsWith('/discoveries/progress')) return shown.progress;
    if (path.startsWith('/discoveries/catch-up')) return shown.progress.account ?? null;
    if (path.startsWith('/discoveries')) return shown.rows;
    throw new Error('Not in the harness.');
  }) as Request, [shown]);
  return (
    <div className="cloud-main" style={{ maxWidth: 960, marginInline: 'auto', padding: 'var(--space-4)' }}>
      <RequestContext.Provider value={request}>
        <BrowserHarmonicMatches resolveTrack={async () => null} home={shown.home} />
      </RequestContext.Provider>
    </div>
  );
}
