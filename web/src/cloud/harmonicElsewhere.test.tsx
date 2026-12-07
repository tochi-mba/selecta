import type { Request } from '../api';
import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { setFlags } from '../flags';
import { fakeBackend } from '../test/backend';
import { forgetAccountMeasured } from './accountFacts';
import { ACCOUNT_BASE, accountDiscoveries } from './accountDiscoveries';
import { BrowserHarmonicMatches } from './BrowserHarmonicMatches';
import { discoveriesFamily, type AccountProgress, type BrowserDiscovery, type DiscoverySong } from './deviceMusicDiscoveries';
import { elsewhereWords } from './harmonicWords';

// cloud.harmonic_elsewhere (T-20261130-14fb): a chord match the account found whose song is held
// only on another of the member's devices is listed to answer, with that device named and Hear off.

const ON = { 'cloud.brain': true, 'discover.harmonic': true, 'cloud.harmonic_matches': true, 'cloud.device_analysis': true, 'cloud.harmonic_elsewhere': true };
const sweep: AccountProgress = { songs: 4, swept: 4, unreadable: 0, measuring: 0, unmeasured: 0, found: 3, waiting: 3 };

const songs: DiscoverySong[] = [
  { id: 1, title: 'One', artist: 'X', playable: false, hearable: true },
  { id: 2, title: 'Two', artist: 'Y', playable: false, hearable: true },
  { id: 3, title: 'Three', artist: 'Z', playable: false, hearable: false, heldElsewhere: { device: 'Studio laptop' } },
  { id: 4, title: 'Four', artist: 'W', playable: false, hearable: false },
];
const ROW = { id: 5, song_a: 1, song_b: 2, title_a: 'One', title_b: 'Two', artist_a: 'X', artist_b: 'Y', status: 'new', score: 0.95, payload: { a_at: 1, a_end: 17, b_at: 2, b_end: 18, bars: 8, transpose: 0, similarity: 0.95 } };
const request = (async (path: string) => {
  if (path.startsWith('/song-facts?')) return { songs: [] };
  // one pair here, one with a song on the laptop, one with a song nowhere at all
  if (path.startsWith('/discoveries?')) return [ROW, { ...ROW, id: 6, song_b: 3, title_b: 'Three' }, { ...ROW, id: 7, song_b: 4, title_b: 'Four' }];
  if (path === '/harmonic-matches/progress') return sweep;
  return {};
}) as Request;

beforeEach(() => {
  forgetAccountMeasured();
  setFlags(ON);
});
afterEach(() => setFlags(null));

describe('a match with a song on another device', () => {
  it('is listed with the device that holds it; a song held nowhere still hides its pair', async () => {
    const family = discoveriesFamily({ songs: async () => songs, account: accountDiscoveries(request, 'ws-1') });
    const rows = await family.answer('GET', '/discoveries', new URLSearchParams())! as BrowserDiscovery[];
    expect(rows.map((row) => row.id)).toEqual([ACCOUNT_BASE + 5, ACCOUNT_BASE + 6]);
    expect(rows[0].elsewhere).toBeUndefined();
    expect(rows[1].elsewhere).toEqual([{ song: 3, title: 'Three', device: 'Studio laptop' }]);
  });

  it('is left out with the flag off, as before', async () => {
    setFlags({ ...ON, 'cloud.harmonic_elsewhere': false });
    const family = discoveriesFamily({ songs: async () => songs, account: accountDiscoveries(request, 'ws-1') });
    const rows = await family.answer('GET', '/discoveries', new URLSearchParams())! as BrowserDiscovery[];
    expect(rows.map((row) => row.id)).toEqual([ACCOUNT_BASE + 5]);
  });

  it('can be answered but not heard, and says where to hear it', async () => {
    const pair: BrowserDiscovery = {
      id: ACCOUNT_BASE + 6, song_a: 1, song_b: 3, title_a: 'One', title_b: 'Three', artist_a: 'X', artist_b: 'Z', status: 'new', score: 0.95,
      payload: { a_at: 1, a_end: 17, b_at: 2, b_end: 18, bars: 8, transpose: 0, method: 'chord_sequence_account', similarity: 0.95, edge_similarity: 0, key_a: '', key_b: '', camelot_a: '8A', camelot_b: '8A' },
      elsewhere: [{ song: 3, title: 'Three', device: 'Studio laptop' }],
    };
    fakeBackend({ 'GET /discoveries': [pair], 'GET /discoveries/progress': { songs: 0, measured: 0, unreadable: 0, account: sweep } });
    render(<BrowserHarmonicMatches resolveTrack={async () => null} home="both" />);
    expect(await screen.findByText(/Three is only on Studio laptop, so this match can’t be heard here\. Open SelectaDJ on Studio laptop to hear it/)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Hear blend' })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Yes/ })).toBeEnabled();
  });
});

describe('the words', () => {
  it('name the device, or say another one when the holdings do not', () => {
    expect(elsewhereWords([{ title: 'Three', device: null }])).toMatch(/^Three is only on another of your devices, so this match can’t be heard here\. Open SelectaDJ on the device that holds it/);
    expect(elsewhereWords([{ title: 'One', device: 'Laptop' }, { title: 'Two', device: 'Laptop' }])).toMatch(/^Both songs are only on Laptop/);
    expect(elsewhereWords([{ title: 'One', device: 'Laptop' }, { title: 'Two', device: 'Phone' }])).toMatch(/^One is only on Laptop and Two only on Phone/);
    expect(elsewhereWords([])).toBe('');
  });
});
