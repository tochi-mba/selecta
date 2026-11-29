import { act, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Link } from '../api';
import { setFlags } from '../flags';
import { fakeBackend, status } from '../test/backend';
import { batchWords, findingWords, fitFor, measuredWords, mergeFindings, songFinding, type Finding, type SongFinding } from './findings';
import { ANNOUNCE_EVERY_MS, LibraryFindings, LiveFindings } from './LiveFindings';
import { Preparing } from './Setup';

const said = vi.hoisted(() => ({ announce: vi.fn() }));
vi.mock('../ui/controls', async (original) => ({ ...(await original<typeof import('../ui/controls')>()), announce: said.announce }));

const song = (id: number, more: Partial<SongFinding> = {}): SongFinding => ({ kind: 'song', key: `song:${id}`, songId: id, title: `Song ${id}`, artist: `Artist ${id}`, bpm: 124, camelot: '8A', ...more });
const row = (id: number, bpm: number | null, camelot: string | null) => ({ id, artist: `Artist ${id}`, title: `Song ${id}`, genre: null, duration: 200, bpm, camelot, lyric_status: null, never: false, priority: false });
const link = (a: number, b: number, phrase: string): Link => ({
  phrase, kind: 'word', a, b, artist_a: 'A', title_a: `Song ${a}`, artist_b: 'B', title_b: `Song ${b}`, line_a: '', line_b: '',
  moves: ['word_blend'], move: 'word_blend', state: { status: 'none', key: `${a}-${b}`, passed: true }, worked: false,
});
const counts = (analysed: number) => ({ total: 9, music: 9, set_aside: 0, analysed, ready: analysed, lyrics: analysed });

beforeEach(() => { said.announce.mockClear(); });
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  setFlags(null);
  window.localStorage.clear();
});

describe('what a finding says (T-20261126-7a23)', () => {
  it('reads a song by what was measured for it, and is no finding when nothing was', () => {
    expect(measuredWords({ bpm: 123.6, camelot: '8A', chorusBar: 33 })).toBe('124 BPM, key 8A, chorus at bar 33');
    expect(measuredWords({ bpm: null, camelot: '9B' })).toBe('key 9B');
    expect(findingWords(song(1))).toBe('Song 1: 124 BPM, key 8A');
    expect(songFinding({ id: 4, title: 'Unreadable', bpm: null, camelot: null })).toBeNull();
    expect(songFinding({ id: 4, title: null, bpm: 120, camelot: '8A' })).toBeNull();
    expect(songFinding({ id: 4, title: 'Zero', bpm: 0, camelot: '' })).toBeNull();
  });

  it('names a lyric link, a harmonic match and a pair whose keys fit in plain words', () => {
    expect(findingWords({ kind: 'link', key: 'l', phrase: 'midnight', from: 'Night Drive', into: 'Midnight City' })).toBe('“midnight”, from Night Drive to Midnight City');
    expect(findingWords({ kind: 'harmonic', key: 'h', from: 'One', into: 'Two' })).toBe('One and Two may share chords');
    expect(findingWords({ kind: 'fit', key: 'f', from: 'One', into: 'Two', camelotA: '8A', camelotB: '9A' })).toBe('One (8A) and Two (9A)');
  });

  it('offers a pair only when both keys sit together and both tempos are close, never by the same artist', () => {
    const fresh = song(5, { bpm: 125, camelot: '9A' });
    expect(fitFor(fresh, [song(1, { bpm: 124, camelot: '8A' })])).toMatchObject({ kind: 'fit', from: 'Song 1', into: 'Song 5', camelotA: '8A', camelotB: '9A' });
    expect(fitFor(fresh, [song(1, { bpm: 124, camelot: '3B' })])).toBeNull();
    expect(fitFor(fresh, [song(1, { bpm: 140, camelot: '8A' })])).toBeNull();
    expect(fitFor(fresh, [song(1, { bpm: null, camelot: '8A' })])).toBeNull();
    expect(fitFor(fresh, [song(1, { artist: 'Artist 5', camelot: '8A' })])).toBeNull();
    expect(fitFor(song(5, { camelot: null }), [song(1)])).toBeNull();
  });

  it('keeps the newest first, each once, and never more than it holds', () => {
    const merged = mergeFindings([song(1), song(2)], [song(3), song(1)], 3);
    expect(merged.map((one) => one.key)).toEqual(['song:3', 'song:1', 'song:2']);
    expect(mergeFindings([song(1), song(2), song(3)], [song(4)], 3).map((one) => one.key)).toEqual(['song:4', 'song:1', 'song:2']);
  });

  it('says a whole batch to a screen reader as one sentence', () => {
    expect(batchWords([])).toBe('');
    expect(batchWords([song(1)])).toBe('Measured: Song 1: 124 BPM, key 8A.');
    expect(batchWords([song(3), song(2), song(1)])).toBe('3 new findings in your music. Latest: Measured: Song 3: 124 BPM, key 8A.');
  });
});

describe('the live findings list', () => {
  it('draws nothing until there is a real finding', () => {
    const { container } = render(<LiveFindings findings={[]} />);
    expect(container.innerHTML).toBe('');
    expect(said.announce).not.toHaveBeenCalled();
  });

  it('lists each finding with its kind, takes no focus and is not a live region itself', () => {
    const findings: Finding[] = [song(2), { kind: 'link', key: 'l', phrase: 'midnight', from: 'Night Drive', into: 'Midnight City' }];
    const before = document.activeElement;
    // the feel's motion off, which is also what reduced motion makes it (feel/root.ts)
    setFlags({ 'app.feel_motion': false });
    render(<LiveFindings findings={findings} />);
    const list = screen.getByRole('region', { name: 'Found in your library so far' });
    expect(list.querySelectorAll('li')).toHaveLength(2);
    expect(list.querySelector('li')).toHaveTextContent('Measured Song 2: 124 BPM, key 8A');
    expect(list.querySelectorAll('li')[1]).toHaveTextContent('Lyric link “midnight”, from Night Drive to Midnight City');
    // a screen reader is told by the app's one polite voice, never by each line changing
    expect(list.querySelector('[aria-live], [role="status"], [role="alert"]')).toBeNull();
    expect(list.querySelector('button, a, input, [tabindex]')).toBeNull();
    expect(document.activeElement).toBe(before);
    // so a line simply appears
    expect(list.querySelector('[data-arrive]')).toBeNull();
  });

  it('with the feel’s motion on a line arrives, and it is the same line', () => {
    render(<LiveFindings findings={[song(2)]} />);
    const line = screen.getByRole('listitem');
    expect(line).toHaveAttribute('data-arrive');
    expect(line).toHaveTextContent('Measured Song 2: 124 BPM, key 8A');
  });

  it('tells a screen reader once for a batch, and at most once every twenty seconds', () => {
    vi.useFakeTimers();
    const { rerender } = render(<LiveFindings findings={[song(1)]} />);
    expect(said.announce).toHaveBeenCalledTimes(1);
    expect(said.announce).toHaveBeenLastCalledWith('Measured: Song 1: 124 BPM, key 8A.');
    // three more arrive quickly: all on screen at once, nothing said yet
    rerender(<LiveFindings findings={[song(2), song(1)]} />);
    rerender(<LiveFindings findings={[song(3), song(2), song(1)]} />);
    rerender(<LiveFindings findings={[song(4), song(3), song(2), song(1)]} />);
    expect(screen.getAllByRole('listitem')).toHaveLength(4);
    expect(said.announce).toHaveBeenCalledTimes(1);
    act(() => { vi.advanceTimersByTime(ANNOUNCE_EVERY_MS); });
    expect(said.announce).toHaveBeenCalledTimes(2);
    expect(said.announce).toHaveBeenLastCalledWith('3 new findings in your music. Latest: Measured: Song 4: 124 BPM, key 8A.');
    // the same findings drawn again say nothing more
    rerender(<LiveFindings findings={[song(4), song(3), song(2), song(1)]} />);
    act(() => { vi.advanceTimersByTime(ANNOUNCE_EVERY_MS * 2); });
    expect(said.announce).toHaveBeenCalledTimes(2);
  });
});

describe('findings read from the Selecta server', () => {
  it('names the songs analysed most recently, a lyric link and a harmonic match, and adds only what is new', async () => {
    let rows = [row(2, 126, '9A'), row(1, 124, '8A')];
    const calls = fakeBackend({
      'GET /songs': () => rows,
      'GET /links': { links: [link(3, 9, 'midnight')], prepared: 0, preparing: 0 },
      'GET /discoveries': [{ id: 7, title_a: 'Song 4', title_b: 'Song 6', status: 'new' }, { id: 8, title_a: 'Song 4', title_b: 'Song 5', status: 'rejected' }],
    });
    const { rerender } = render(<LibraryFindings counts={counts(2)} />);
    const list = await screen.findByRole('region', { name: 'Found in your library so far' });
    expect(calls.map((call) => call.path)).toContain('/songs?state=ready&order=analysed&limit=5');
    const lines = () => [...list.querySelectorAll('li')].map((line) => line.textContent);
    expect(lines()).toEqual([
      'Lyric link “midnight”, from Song 3 to Song 9',
      'Harmonic match Song 4 and Song 6 may share chords',
      'Keys that fit Song 1 (8A) and Song 2 (9A)',
      'Measured Song 2: 126 BPM, key 9A',
      'Measured Song 1: 124 BPM, key 8A',
    ]);
    // one more song is analysed: it leads the list, and nothing already read is added again
    rows = [row(5, 100, '2B'), ...rows];
    rerender(<LibraryFindings counts={counts(3)} />);
    await waitFor(() => expect(lines()[0]).toBe('Measured Song 5: 100 BPM, key 2B'));
    expect(lines()).toHaveLength(5);
    expect(lines().filter((line) => line?.startsWith('Lyric link'))).toHaveLength(1);
  });

  it('shows nothing when the server has nothing, or cannot be asked, and never a line for a song without measurements', async () => {
    fakeBackend({ 'GET /songs': [row(1, null, null)] });
    const { container } = render(<LibraryFindings counts={counts(1)} />);
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(container.innerHTML).toBe('');
  });

  it('with its flag off asks nothing and first run shows its word connections as before', async () => {
    setFlags({ 'library.live_findings': false });
    const calls = fakeBackend({ 'GET /songs': [row(1, 124, '8A')], 'GET /links': { links: [link(3, 9, 'midnight')], prepared: 0, preparing: 0 } });
    render(<Preparing status={status({ counts: counts(2) })} onAnalyse={vi.fn()} />);
    expect(await screen.findByText(/can hand off into/)).toBeInTheDocument();
    expect(calls.filter((call) => call.path.includes('order=analysed'))).toEqual([]);
    expect(document.querySelector('[data-live-findings]')).toBeNull();
    expect(document.querySelector('[data-scan-reveals]')).not.toBeNull();
  });

  it('on first run it takes the place of the word connections list, with the counts untouched', async () => {
    fakeBackend({ 'GET /songs': [row(1, 124, '8A')], 'GET /links': { links: [link(3, 9, 'midnight')], prepared: 0, preparing: 0 } });
    render(<Preparing status={status({ counts: counts(2) })} onAnalyse={vi.fn()} />);
    expect(await screen.findByText('Song 1: 124 BPM, key 8A')).toBeInTheDocument();
    expect(document.querySelector('[data-scan-reveals]')).toBeNull();
    expect(screen.getByRole('list', { name: 'Library preparation' })).toBeInTheDocument();
    expect(screen.getAllByRole('heading', { name: 'Found in your library so far' })).toHaveLength(1);
  });
});
