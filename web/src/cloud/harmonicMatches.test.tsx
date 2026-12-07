import type { Request } from '../api';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import type { MediaResolver, ResolvedTrack } from '../media';
import { fakeBackend } from '../test/backend';
import { forgetAccountMeasured } from './accountFacts';
import { ACCOUNT_BASE, accountDiscoveries } from './accountDiscoveries';
import { BrowserHarmonicMatches } from './BrowserHarmonicMatches';
import { discoveriesFamily, type AccountProgress, type BrowserDiscovery, type ChordAudition, type DiscoverySong, type ProfileProgress } from './deviceMusicDiscoveries';
import { bothTempo, chordSteps, chordTrack, parseChord } from './harmonicAudition';
import { accountWords, emptyWords, introWords } from './harmonicWords';

// cloud.harmonic_matches: Harmonic matches finds the Desktop's chord matches in everything the
// account has measured (the cloud studio's songs too), compares while the page is open, plays the
// Desktop's audition from wherever each song plays, and says what is true for where the music lives.

const WHOLE = { 'cloud.brain': true, 'discover.harmonic': true, 'cloud.harmonic_matches': true, 'cloud.device_analysis': true };
const sweep = (more: Partial<AccountProgress> = {}): AccountProgress => ({ songs: 750, swept: 750, unreadable: 0, measuring: 0, unmeasured: 0, found: 12, waiting: 12, ...more });
const chordPair = (id: number, title_a: string, title_b: string, transpose = 0): BrowserDiscovery => ({
  id: ACCOUNT_BASE + id, song_a: id * 10 + 1, song_b: id * 10 + 2, title_a, title_b, artist_a: `Artist of ${title_a}`, artist_b: `Artist of ${title_b}`, status: 'new',
  payload: { a_at: 30, a_end: 46, b_at: 60, b_end: 76, bars: 8, transpose, method: 'chord_sequence_account', similarity: 0.95, edge_similarity: 0, key_a: '', key_b: '', camelot_a: '8A', camelot_b: '9A' },
  score: 0.95,
});
const heard = (row: BrowserDiscovery, semitones = 0, bSeconds = 16): ChordAudition => ({
  kind: 'chords', chords: ['Am', 'F', 'C', 'G', 'Am', 'F', 'C', 'G'], bar_starts: [0, 2, 4, 6, 8, 10, 12, 14], seconds: 16, semitones,
  b_chords: ['Am', 'F', 'C', 'G', 'Am', 'F', 'C', 'G'], b_bar_starts: [0, 2, 4, 6, 8, 10, 12, 14], b_seconds: bSeconds,
  a: { song: row.song_a, from: 30, to: 46, gain_db: 0 }, b: { song: row.song_b, from: 60, to: 76, gain_db: 0 },
});
const nothingHere: ProfileProgress = { songs: 0, measured: 0, unreadable: 0 };

beforeEach(() => {
  forgetAccountMeasured();
  setFlags(WHOLE);
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(async () => {});
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  let made = 0;
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => `blob:step-${made += 1}`), revokeObjectURL: vi.fn() }));
  // one second of quiet stereo: enough for the stretches to be cut from
  vi.stubGlobal('OfflineAudioContext', class {
    async decodeAudioData() {
      const data = new Float32Array(32_000 * 90);
      return { sampleRate: 32_000, numberOfChannels: 2, length: data.length, getChannelData: () => data };
    }
  });
});
afterEach(() => { setFlags(null); vi.unstubAllGlobals(); });

describe('Harmonic matches over the whole account', () => {
  it('a cloud library of 750 songs: no word about this device, and every song compared', async () => {
    fakeBackend({ 'GET /discoveries': [chordPair(7, 'First', 'Second')], 'GET /discoveries/progress': { ...nothingHere, account: sweep() } });
    render(<BrowserHarmonicMatches resolveTrack={async () => null} home="cloud_library" />);
    expect(await screen.findByRole('heading', { level: 3, name: 'First and Second' })).toBeVisible();
    const page = screen.getByRole('main');
    expect(page).not.toHaveTextContent(/this device/);
    expect(page).toHaveTextContent('SelectaDJ follows the chords of every song in your cloud library bar by bar, the way SelectaDJ on a computer does');
    expect(page).toHaveTextContent('Your answers are kept with your account, on every device, and never add anything to a mix.');
    expect(page).toHaveTextContent('All 750 measured songs compared with each other.');
    expect(page).toHaveTextContent('Chord match, a suggestion to check by ear, not a verified match');
    expect(screen.getByRole('heading', { level: 2, name: 'Songs that might share chords' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Hear blend' })).toBeVisible();
  });

  it('keeps comparing while the page is open and songs are left, and says what is still measured', async () => {
    const calls = fakeBackend({
      'GET /discoveries': [],
      'GET /discoveries/progress': { ...nothingHere, account: sweep({ swept: 100, measuring: 40, found: 0, waiting: 0 }) },
      'POST /discoveries/catch-up': sweep({ swept: 130, measuring: 40, found: 0, waiting: 0, swept_now: 0 }),
    });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      render(<BrowserHarmonicMatches resolveTrack={async () => null} home="cloud_library" />);
      expect(await screen.findByText('40 songs in your cloud library are still being measured. Matches with them turn up as each one finishes.')).toBeVisible();
      expect(screen.getByText(/100 songs of 750 compared with every other so far/)).toBeVisible();
      expect(screen.getByText('No harmonic matches yet. They turn up as songs are measured and compared.')).toBeVisible();
      await vi.advanceTimersByTimeAsync(4500);
      await waitFor(() => expect(calls.some((call) => call.path === '/discoveries/catch-up')).toBe(true));
      expect(await screen.findByText(/130 songs of 750 compared with every other so far/)).toBeVisible();
    } finally {
      vi.useRealTimers();
    }
  });

  it('plays the chords SelectaDJ heard, then each song with them underneath, from wherever it plays', async () => {
    const row = chordPair(7, 'First', 'Second');
    const calls = fakeBackend({ 'GET /discoveries': [row], 'GET /discoveries/progress': { ...nothingHere, account: sweep() }, [`POST /discoveries/${row.id}/hear`]: heard(row) });
    const anywhere = vi.fn<MediaResolver>(async (id) => ({ id, data: async () => new ArrayBuffer(8) }) as ResolvedTrack);
    const deviceOnly = vi.fn<MediaResolver>(async () => null);
    render(<BrowserHarmonicMatches resolveTrack={deviceOnly} hearTrack={anywhere} home="both" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Hear blend' }));
    // four short WAVs and a stretch are made first, which takes a moment in a test DOM
    expect(await screen.findByText('Now playing: The chords SelectaDJ heard', undefined, { timeout: 8000 })).toBeVisible();
    expect(anywhere.mock.calls.map(([id]) => id).sort()).toEqual([71, 72]);
    expect(deviceOnly).not.toHaveBeenCalled();
    const stages = within(screen.getByRole('list', { name: 'Four stages to hear' })).getAllByRole('button');
    expect(stages.map((stage) => stage.textContent?.replace(/^\d\s*/, ''))).toEqual([
      'The chords SelectaDJ heard', 'First, with those chords', 'Second, with those chords in its own key', 'Both at once',
    ]);
    expect(screen.getByRole('img', { name: 'The chords SelectaDJ heard: Am, F, C, G, Am, F, C, G' })).toBeVisible();
    const player = screen.getByTestId('excerpt-player') as HTMLAudioElement;
    fireEvent.ended(player);
    expect(await screen.findByText('Now playing: First, with those chords')).toBeVisible();
    fireEvent.ended(player);
    fireEvent.ended(player);
    fireEvent.ended(player);
    expect(await screen.findByText('Nothing is playing')).toBeVisible();
    expect(calls.filter((call) => call.path === `/discoveries/${row.id}/hear`)).toHaveLength(1);
  });

  it('says so when a song plays from nowhere here', async () => {
    const row = chordPair(7, 'First', 'Second');
    fakeBackend({ 'GET /discoveries': [row], 'GET /discoveries/progress': { ...nothingHere, account: sweep() }, [`POST /discoveries/${row.id}/hear`]: heard(row) });
    render(<BrowserHarmonicMatches resolveTrack={async () => null} hearTrack={async () => null} home="cloud_library" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Hear blend' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/can’t be played from here right now/);
  });
});

describe('the words, for each kind of account', () => {
  it('says what is compared, for music in the cloud library, on devices or both', () => {
    expect(introWords({ whole: true, home: 'cloud_library', keyPairs: false })).not.toMatch(/this device|your devices/);
    expect(introWords({ whole: true, home: 'both', keyPairs: true })).toMatch(/in your cloud library and on your devices.*Songs on this device that your account hasn’t measured yet are paired by their whole-song key instead/);
    expect(introWords({ whole: true, home: 'device', keyPairs: true })).toMatch(/every song your account has measured on your devices/);
    expect(introWords({ whole: false, home: 'device', keyPairs: true })).toMatch(/It doesn’t follow the chords bar by bar/);
    for (const home of ['cloud_library', 'device', 'both'] as const) expect(introWords({ whole: true, home, keyPairs: true })).not.toContain(String.fromCodePoint(0x2014));
  });

  // cloud.harmonic_answers_shape_mixes: the account's planner follows a Yes or No on a chord match
  it('says what an answer does once the planner follows them, and only for chord matches', () => {
    const cloudOnly = introWords({ whole: true, home: 'cloud_library', keyPairs: false, shapes: true });
    expect(cloudOnly).toContain('Your answers are kept with your account and shape the mixes SelectaDJ makes for you. A Yes brings the two songs together when both are in a mix, and a No stops SelectaDJ pairing them for harmony.');
    expect(cloudOnly).not.toMatch(/never add anything to a mix/);
    const both = introWords({ whole: true, home: 'both', keyPairs: true, shapes: true });
    expect(both).toMatch(/Answers on chord matches are kept with your account and shape the mixes SelectaDJ makes for you\./);
    // a key match's answer stays in this browser, which no planner reads
    expect(both).toMatch(/Answers on key matches stay in this browser and never add anything to a mix\.$/);
    // without the account's chord matches there is nothing for the planner to follow
    expect(introWords({ whole: false, home: 'device', keyPairs: true, shapes: true })).toMatch(/never add anything to a mix\.$/);
    for (const text of [cloudOnly, both]) expect(text).not.toContain(String.fromCodePoint(0x2014));
  });

  it('the page says it with the flag on and keeps the old words with it off', async () => {
    setFlags({ ...WHOLE, 'cloud.harmonic_answers_shape_mixes': true });
    fakeBackend({ 'GET /discoveries': [chordPair(7, 'First', 'Second')], 'GET /discoveries/progress': { ...nothingHere, account: sweep() } });
    const { unmount } = render(<BrowserHarmonicMatches resolveTrack={async () => null} home="cloud_library" />);
    expect(await screen.findByRole('heading', { level: 3, name: 'First and Second' })).toBeVisible();
    expect(screen.getByRole('main')).toHaveTextContent('Your answers are kept with your account and shape the mixes SelectaDJ makes for you.');
    expect(screen.getByRole('main')).not.toHaveTextContent(/never add anything to a mix/);
    unmount();
    setFlags({ ...WHOLE, 'cloud.harmonic_answers_shape_mixes': false });
    fakeBackend({ 'GET /discoveries': [chordPair(7, 'First', 'Second')], 'GET /discoveries/progress': { ...nothingHere, account: sweep() } });
    render(<BrowserHarmonicMatches resolveTrack={async () => null} home="cloud_library" />);
    expect(await screen.findByRole('heading', { level: 3, name: 'First and Second' })).toBeVisible();
    expect(screen.getByRole('main')).toHaveTextContent('Your answers are kept with your account, on every device, and never add anything to a mix.');
  });

  it('says how far comparing has got, a small library, and songs that cannot be read', () => {
    expect(accountWords(sweep({ songs: 1, swept: 1 }), 0)).toEqual(['Harmonic matches need at least two measured songs. Add more music, and pairs turn up as each song is measured.']);
    expect(accountWords(sweep({ songs: 3000, swept: 1200, measuring: 1, unreadable: 2 }), 0)).toEqual([
      '1 song in your cloud library is still being measured. Matches with it turn up as each one finishes.',
      '1,200 songs of 3,000 compared with every other so far. The rest are compared while this page is open, and more pairs can turn up.',
      '2 measured songs couldn’t be read, so they aren’t compared.',
    ]);
  });

  it('says apart the songs the cloud studio could not measure, and where to try them again', async () => {
    expect(accountWords(sweep({ measuring: 2, failed: 3, too_long: 1 }), 0)).toEqual([
      '2 songs in your cloud library are still being measured. Matches with them turn up as each one finishes.',
      '3 songs in your cloud library couldn’t be measured, so they aren’t compared until they are tried again.',
      '1 song in your cloud library is longer than the cloud studio measures, so it isn’t compared.',
      'All 750 measured songs compared with each other.',
    ]);
    // nothing more is on its way once the rest are compared: failed ones are not "still going"
    expect(emptyWords({ whole: true, account: sweep({ failed: 3, found: 0, waiting: 0 }), deviceSongs: 0, deviceDone: true })).toMatch(/No two of your songs/);
    fakeBackend({ 'GET /discoveries': [], 'GET /discoveries/progress': { ...nothingHere, account: sweep({ failed: 1, found: 0, waiting: 0 }) } });
    render(<BrowserHarmonicMatches resolveTrack={async () => null} home="cloud_library" upload={{ path: '/cloud/upload', label: 'Upload music' }} />);
    expect(await screen.findByText('1 song in your cloud library couldn’t be measured, so it isn’t compared until it is tried again.')).toBeVisible();
    expect(screen.getByRole('link', { name: 'See why and try again on Upload music' })).toHaveAttribute('href', '/cloud/upload');
  });

  it('says why the list is empty', () => {
    expect(emptyWords({ whole: true, account: sweep({ found: 0, waiting: 0 }), deviceSongs: 0, deviceDone: true })).toBe('No two of your songs share a run of chords closely enough yet. More can turn up as you add music.');
    expect(emptyWords({ whole: true, account: sweep({ waiting: 3 }), deviceSongs: 0, deviceDone: true })).toMatch(/3 matches are between songs that don’t play from here/);
    expect(emptyWords({ whole: false, account: null, deviceSongs: 4, deviceDone: false })).toBe('No harmonic matches yet. They turn up as more of the songs on this device are measured.');
  });
});

describe('the audition, made in the browser', () => {
  it('reads chord names and plays them on their bars', () => {
    expect(parseChord('F#m')).toEqual({ root: 6, minor: true });
    expect(parseChord('Bb')).toEqual({ root: 10, minor: false });
    expect(parseChord('H')).toBeNull();
    const track = chordTrack(['C', 'Am'], [0, 1], 2, 8000);
    expect(track.length).toBe(16_000);
    expect(Math.max(...track.slice(0, 8000).map(Math.abs))).toBeGreaterThan(0.1);
    expect(Math.max(...track.slice(8000).map(Math.abs))).toBeGreaterThan(0.1);
  });

  it('offers both at once only in one key and within the browser stretch', () => {
    const row = chordPair(1, 'A', 'B');
    expect(bothTempo(heard(row, 0, 16.8))).toBeCloseTo(1.05);
    expect(bothTempo(heard(row, 2, 16))).toBeNull();
    expect(bothTempo(heard(row, 0, 20))).toBeNull();
    expect(chordSteps(null, { a: 'A', b: 'B' })).toHaveLength(3);
  });
});

describe('the family, with the account sweep', () => {
  const songs: DiscoverySong[] = [
    { id: 1, title: 'One', artist: 'X', playable: false, hearable: true },
    { id: 2, title: 'Two', artist: 'Y', playable: false, hearable: true },
    { id: 3, title: 'Three', artist: 'Z', playable: false, hearable: false },
  ];
  const ROW = { id: 5, song_a: 1, song_b: 2, title_a: 'One', title_b: 'Two', artist_a: 'X', artist_b: 'Y', status: 'new', score: 0.95, payload: { a_at: 1, a_end: 17, b_at: 2, b_end: 18, bars: 8, transpose: 0, similarity: 0.95 } };
  const request = (async (path: string) => {
    if (path.startsWith('/song-facts?')) return { songs: [] };
    if (path.startsWith('/discoveries?')) return [ROW, { ...ROW, id: 6, song_b: 3 }];
    if (path === '/harmonic-matches/progress') return sweep();
    if (path === '/harmonic-matches/sweep') return sweep({ swept_now: 4 });
    if (path === '/harmonic-matches/5/hear') return { ...heard(chordPair(0, 'One', 'Two')), kind: undefined };
    return {};
  }) as Request;

  it('lists pairs heard from the cloud library, says the sweep, and hears the chords', async () => {
    const family = discoveriesFamily({ songs: async () => songs, account: accountDiscoveries(request, 'ws-1') });
    const rows = await family.answer('GET', '/discoveries', new URLSearchParams())! as BrowserDiscovery[];
    expect(rows.map((row) => row.id)).toEqual([ACCOUNT_BASE + 5]);
    const progress = await family.answer('GET', '/discoveries/progress', new URLSearchParams())! as ProfileProgress;
    expect(progress).toEqual({ songs: 0, measured: 0, unreadable: 0, account: sweep() });
    expect(await family.answer('POST', '/discoveries/catch-up', new URLSearchParams())).toEqual(sweep({ swept_now: 4 }));
    const plan = await family.answer('POST', `/discoveries/${ACCOUNT_BASE + 5}/hear`, new URLSearchParams()) as ChordAudition;
    expect(plan.kind).toBe('chords');
    expect(plan.chords).toHaveLength(8);
  });

  it('with the flag off, only pairs whose songs play on this device, as before', async () => {
    setFlags({ ...WHOLE, 'cloud.harmonic_matches': false });
    const family = discoveriesFamily({ songs: async () => songs, account: accountDiscoveries(request, 'ws-1') });
    expect(await family.answer('GET', '/discoveries', new URLSearchParams())).toEqual([]);
    expect(await family.answer('POST', '/discoveries/catch-up', new URLSearchParams())).toBeNull();
  });
});
