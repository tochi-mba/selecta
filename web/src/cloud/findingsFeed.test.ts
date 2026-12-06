import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { SongFacts } from '../dsp/analysis/song';
import type { TonalProfile } from '../dsp/analysis/tonalProfile';
import { setFlags } from '../flags';
import type { StoredSong } from '../media';
import { findingWords } from '../views/findings';
import { clearDeviceFindings, deviceFindings, noteAccountMatches, noteSongMeasured } from './findingsFeed';
import type { ProfileRecord } from './tonalProfiles';

const sha = (id: number) => String(id).padStart(64, '0');
const stored = (id: number, title: string, artist = `Artist ${id}`): StoredSong => ({
  songId: id, identity: { content_sha256: sha(id), title, artist }, ref: { kind: 'repick', name: `${title || `file-${id}`}.mp3`, size: 1 }, importedAt: 1,
});
const profile = (camelot: string): TonalProfile => ({ implementation: 't', chroma: [], intro: [], outro: [], key: 'A', mode: 'minor', confidence: 0.8, camelot, durationS: 200 });
const profiles = (records: Record<number, ProfileRecord>) => ({
  records: async () => new Map(Object.entries(records).map(([id, record]) => [sha(Number(id)), record] as const)),
});
const facts = (bpm: number, camelot: string, chorus?: number): SongFacts => ({
  implementation: 'd', analysis_version: 1, beat_source: 'b', beat_confidence: 1, sample_rate: 44100, duration_s: 200, arrays: null,
  row: { bpm, constant_tempo: 1, grid_confidence: 1, beats_per_bar: 4, key: 'A minor', camelot, key_confidence: 1, key_agrees_chroma: 1, lufs: -9, peak_db: -1, energy: 0.5, timbre: [],
    sections: chorus === undefined ? [] : [{ start_bar: 0, end_bar: chorus, label: 'intro', energy: 0.2, group: 0, chorus_prob: 0 }, { start_bar: chorus, end_bar: chorus + 16, label: 'chorus', energy: 0.9, group: 1, chorus_prob: 0.9 }] },
});
const none = async () => null;
const lines = (workspace = 'w1') => deviceFindings(workspace).map((one) => `${one.kind}: ${findingWords(one)}`);

beforeEach(() => clearDeviceFindings());
afterEach(() => { setFlags(null); clearDeviceFindings(); });

describe('what this device just measured (T-20261126-7a23, cloud)', () => {
  it('adds a line for a song from the key profile the profiler really kept for it', async () => {
    await noteSongMeasured('w1', stored(1, 'Night Drive'), profiles({ 1: { sha: sha(1), implementation: 't', profile: profile('8A') } }), none);
    expect(lines()).toEqual(['song: Night Drive: key 8A']);
  });

  it('says tempo, key and the first chorus where the whole song was measured (cloud.device_analysis)', async () => {
    setFlags({ 'cloud.device_analysis': true });
    await noteSongMeasured('w1', stored(2, 'Midnight City'), profiles({}), async () => facts(123.7, '9A', 32));
    expect(lines()).toEqual(['song: Midnight City: 124 BPM, key 9A, chorus at bar 33']);
    // the next song's key and tempo sit with it, so the pair is named too, newest first
    await noteSongMeasured('w1', stored(3, 'Ocean'), profiles({}), async () => facts(125, '8A'));
    expect(lines()).toEqual(['fit: Midnight City (9A) and Ocean (8A)', 'song: Ocean: 125 BPM, key 8A', 'song: Midnight City: 124 BPM, key 9A, chorus at bar 33']);
  });

  it('with whole-song measuring off it never reads the facts store', async () => {
    setFlags({ 'cloud.device_analysis': false });
    let read = 0;
    await noteSongMeasured('w1', stored(2, 'Midnight City'), profiles({ 2: { sha: sha(2), implementation: 't', profile: profile('9A') } }), async () => { read += 1; return facts(124, '1A'); });
    expect(read).toBe(0);
    expect(lines()).toEqual(['song: Midnight City: key 9A']);
  });

  it('adds nothing for a song that could not be read, and falls back to the file name for a song with no title tag', async () => {
    await noteSongMeasured('w1', stored(4, 'Too Long'), profiles({ 4: { sha: sha(4), implementation: 't', unreadable: 'too_long' } }), none);
    await noteSongMeasured('w1', stored(5, 'Never Measured'), profiles({}), none);
    expect(lines()).toEqual([]);
    await noteSongMeasured('w1', stored(6, ''), profiles({ 6: { sha: sha(6), implementation: 't', profile: profile('2B') } }), none);
    expect(lines()).toEqual(['song: file-6: key 2B']);
  });

  it('keeps one account’s findings from another account in the same tab', async () => {
    await noteSongMeasured('w1', stored(1, 'Night Drive'), profiles({ 1: { sha: sha(1), implementation: 't', profile: profile('8A') } }), none);
    expect(lines('w2')).toEqual([]);
    await noteSongMeasured('w2', stored(9, 'Other Song'), profiles({ 9: { sha: sha(9), implementation: 't', profile: profile('5A') } }), none);
    expect(lines('w2')).toEqual(['song: Other Song: key 5A']);
    expect(lines('w1')).toEqual([]);
  });

  it('holds only the newest few lines', async () => {
    for (let id = 1; id <= 8; id += 1) {
      await noteSongMeasured('w1', stored(id, `Song ${id}`, 'Same Artist'), profiles({ [id]: { sha: sha(id), implementation: 't', profile: profile('8A') } }), none);
    }
    expect(lines()).toHaveLength(5);
    expect(lines()[0]).toBe('song: Song 8: key 8A');
  });

  it('with library.live_findings off it reads nothing and adds nothing', async () => {
    setFlags({ 'library.live_findings': false });
    let asked = 0;
    await noteSongMeasured('w1', stored(1, 'Night Drive'), { records: async () => { asked += 1; return new Map(); } }, none);
    expect(asked).toBe(0);
    expect(lines()).toEqual([]);
  });
});

describe('the account’s harmonic matches in the list (T-20261129-50b5)', () => {
  const rows = [
    { id: 7, title_a: 'Night Drive', title_b: 'Ocean', status: 'new' },
    { id: 8, title_a: 'Blue', title_b: 'Moon', status: 'rejected' },
    { id: 9, title_a: 'Lift', title_b: 'Peak', status: 'approved' },
    { id: 10, title_a: 'Third', title_b: 'One' },
  ];

  it('reads what the account found once a visit, with a GET that starts no sweep, and lists two', async () => {
    const asked: string[] = [];
    const read = async (path: string) => { asked.push(path); return rows; };
    await noteAccountMatches('w1', read);
    await noteAccountMatches('w1', read);
    expect(asked).toEqual(['/discoveries?limit=3']);
    expect(lines()).toEqual(['harmonic: Night Drive and Ocean may share chords', 'harmonic: Lift and Peak may share chords']);
    // a song measured afterwards joins the same list
    await noteSongMeasured('w1', stored(1, 'Night Drive'), profiles({ 1: { sha: sha(1), implementation: 't', profile: profile('8A') } }), none);
    expect(lines()[0]).toBe('song: Night Drive: key 8A');
  });

  it('adds nothing with library.live_findings off, or when the read fails', async () => {
    setFlags({ 'library.live_findings': false });
    const asked: string[] = [];
    await noteAccountMatches('w1', async (path) => { asked.push(path); return rows; });
    expect(asked).toEqual([]);
    setFlags(null);
    await noteAccountMatches('w2', async () => { throw new Error('offline'); });
    expect(lines('w2')).toEqual([]);
  });
});
