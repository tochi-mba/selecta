import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import type { ResolvedTrack } from '../media';
import type { ChordAudition } from './deviceMusicDiscoveries';
import { bothTempo, chordSteps, makeChordAudition } from './harmonicAudition';

// cloud.harmonic_both_keys (T-20261130-507d): a chord match in two keys gets its fourth stage, both
// at once, with the second song fitted to the first's length and moved to the first one's key.

const ON = { 'cloud.brain': true, 'discover.harmonic': true, 'cloud.harmonic_matches': true, 'cloud.harmonic_both_keys': true };

const plan = (semitones: number, bSeconds = 16.8): ChordAudition => ({
  kind: 'chords', chords: ['Am', 'F', 'C', 'G'], bar_starts: [0, 4, 8, 12], seconds: 16, semitones,
  b_chords: ['Bm', 'G', 'D', 'A'], b_bar_starts: [0, 4.2, 8.4, 12.6], b_seconds: bSeconds,
  a: { song: 1, from: 30, to: 46, gain_db: 0 }, b: { song: 2, from: 60, to: 76.8, gain_db: -1 },
});

const track = (id: number): ResolvedTrack => ({ id, data: async () => new ArrayBuffer(8) });
const resolve = async (id: number) => track(id);

beforeEach(() => {
  setFlags(ON);
  let made = 0;
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => `blob:step-${made += 1}`), revokeObjectURL: vi.fn() }));
  vi.stubGlobal('OfflineAudioContext', class {
    async decodeAudioData() {
      const data = new Float32Array(8_000 * 90).fill(0.1);
      return { sampleRate: 8_000, numberOfChannels: 2, length: data.length, getChannelData: () => data };
    }
  });
});
afterEach(() => { setFlags(null); vi.unstubAllGlobals(); });

const fitted = async (channels: Float32Array[]) => channels.map((channel) => channel.slice(0, 16 * 8_000));

describe('both at once for a match in two keys', () => {
  it('is offered within the browser stretch, in any key', () => {
    expect(bothTempo(plan(2))).toBeCloseTo(1.05);
    expect(bothTempo(plan(-5))).toBeCloseTo(1.05);
    expect(bothTempo(plan(2, 20))).toBeNull();
    expect(chordSteps(plan(2), { a: 'A', b: 'B' }).map((step) => step.key)).toEqual(['chords', 'a', 'b', 'both']);
  });

  it('moves the fitted second song by the match\'s semitones, then plays both', async () => {
    const shift = vi.fn(async (channels: Float32Array[], _semitones: number) => channels.map((channel) => channel.map((value) => value * 0.5)));
    const urls = await makeChordAudition(plan(-3), resolve, 8_000, fitted, shift);
    expect(urls).toHaveLength(4);
    expect(shift).toHaveBeenCalledTimes(1);
    expect(shift.mock.calls[0][1]).toBe(-3);
    expect(shift.mock.calls[0][0][0]).toHaveLength(16 * 8_000);
  });

  it('uses the render\'s own key move by default, loaded here', async () => {
    expect(await makeChordAudition(plan(2), resolve, 8_000, fitted)).toHaveLength(4);
  });

  it('leaves the stage out where the shifter can\'t load, and never shifts a match in one key', async () => {
    expect(await makeChordAudition(plan(4), resolve, 8_000, fitted, async () => null)).toHaveLength(3);
    const shift = vi.fn(async (channels: Float32Array[]) => channels);
    expect(await makeChordAudition(plan(0), resolve, 8_000, fitted, shift)).toHaveLength(4);
    expect(shift).not.toHaveBeenCalled();
  });

  it('with the flag off, only a match in one key has it, as before', async () => {
    setFlags({ ...ON, 'cloud.harmonic_both_keys': false });
    expect(bothTempo(plan(2))).toBeNull();
    expect(chordSteps(plan(2), { a: 'A', b: 'B' })).toHaveLength(3);
    const shift = vi.fn(async (channels: Float32Array[]) => channels);
    expect(await makeChordAudition(plan(2), resolve, 8_000, fitted, shift)).toHaveLength(3);
    expect(shift).not.toHaveBeenCalled();
  });
});
