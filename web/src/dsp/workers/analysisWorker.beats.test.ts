import { describe, expect, it } from 'vitest';
import { renderSong, type SynthSong } from '../analysis/synth';
import type { BeatRuntime } from '../analysis/beatThis/runtime';
import { analyseRequest, keptBeatSource } from './analysisWorker';

// The analysis worker with the neural beat tracker (docs/engineering/device-beats.md): a `song`
// asked with `beatModel` runs Beat This, reports its time for the benchmark, and falls back to
// the interim source for that song, saying why, when the model will not load or run.

const files = import.meta.glob('../golden/device-analysis/break-174-f-minor.json', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const song = (JSON.parse(Object.values(files)[0]) as { song: SynthSong }).song;
const SHA = 'a'.repeat(64);

function request(beatModel?: { sha256: string }) {
  return { id: 1, sampleRate: song.sampleRate, pcm: new Float32Array(0), tasks: ['song' as const], channels: renderSong(song), ...(beatModel ? { beatModel } : {}) };
}

/** A runtime that predicts nothing anywhere: no beats, so the song has no steady beat. */
const silentRuntime: BeatRuntime = {
  backend: 'wasm',
  run: async (_spect, frames) => ({ beat: new Float32Array(frames).fill(-5), downbeat: new Float32Array(frames).fill(-5) }),
  release: async () => undefined,
};

describe('the worker with Beat This', () => {
  it('measures with the tracker and reports how long it took', async () => {
    const answer = await analyseRequest(request({ sha256: SHA }), async () => silentRuntime);
    expect(answer.facts?.beat_source).toBe('web-beatthis-small0-1');
    expect(answer.facts?.error).toBe('no steady beat found');
    expect(answer.beatMs).toBeGreaterThanOrEqual(0);
    expect(answer.beatFallback).toBeUndefined();
  });

  it('falls back to the interim source for this song when the model will not load, and says why', async () => {
    const answer = await analyseRequest(request({ sha256: 'b'.repeat(64) }), async () => { throw new Error('the beat model in storage does not match its fingerprint'); });
    expect(answer.facts?.beat_source).toBe('web-onset-comb-beats-1');
    expect(answer.beatFallback).toBe('the beat model in storage does not match its fingerprint');
    expect(answer.beatMs).toBeUndefined();
  });

  it('runs the interim source as before when no model is named, or the name is not a fingerprint', async () => {
    let loads = 0;
    const load = async () => { loads += 1; return silentRuntime; };
    expect((await analyseRequest(request(), load)).facts?.beat_source).toBe('web-onset-comb-beats-1');
    expect((await analyseRequest(request({ sha256: '../../etc' }), load)).facts?.beat_source).toBe('web-onset-comb-beats-1');
    expect(loads).toBe(0);
  });
});

describe('the worker with beats kept from an older measurement (audit C11)', () => {
  it('measures the rest with them, names their source, and loads no tracker', async () => {
    const first = (await analyseRequest(request())).facts!;
    expect(first.arrays?.raw_beats.length).toBeGreaterThan(8);
    let loads = 0;
    const kept = {
      beats: Float64Array.from(first.arrays!.raw_beats),
      downbeats: Float64Array.from(first.arrays!.raw_downbeats),
      confidence: 0.77,
      implementation: 'web-beatthis-small0-1',
    };
    const answer = await analyseRequest({ ...request({ sha256: SHA }), keptBeats: kept }, async () => { loads += 1; return silentRuntime; });
    expect(loads).toBe(0);
    expect(answer.beatMs).toBeUndefined();
    const facts = answer.facts!;
    expect(facts.beat_source).toBe('web-beatthis-small0-1');
    expect(facts.beat_confidence).toBe(0.77);
    // the raw beats are kept as float32, so the grid fitted to them moves by a hair at most
    const beats = facts.arrays!.beats;
    expect(beats.length).toBe(first.arrays!.beats.length);
    const moved = Math.max(...Array.from(beats, (time, k) => Math.abs(time - first.arrays!.beats[k])));
    expect(moved).toBeLessThan(1e-3);
    expect(facts.row?.bpm).toBeCloseTo(first.row!.bpm, 1);
    expect(facts.row?.camelot).toBe(first.row?.camelot);
    expect(facts.arrays?.tone_low_bars?.length).toBe(facts.arrays?.bar_starts.length);
  }, 60_000);

  it('takes only a well-formed estimate', () => {
    const good = { beats: Float64Array.from([0.5, 1, 1.5]), downbeats: Float64Array.from([0.5]), confidence: 3, implementation: 'web-onset-comb-beats-1' };
    const source = keptBeatSource(good);
    expect(source?.implementation).toBe('web-onset-comb-beats-1');
    expect(source?.beats(new Float32Array(0), 22050).confidence).toBe(1);
    expect(keptBeatSource(undefined)).toBeNull();
    expect(keptBeatSource({ ...good, implementation: '' })).toBeNull();
    expect(keptBeatSource({ ...good, beats: Float64Array.from([0.5]) })).toBeNull();
    expect(keptBeatSource({ ...good, beats: Float64Array.from([1, 0.5, 2]) })).toBeNull();
    expect(keptBeatSource({ ...good, beats: Float64Array.from([0.5, Number.NaN, 2]) })).toBeNull();
    expect(keptBeatSource({ ...good, downbeats: Float64Array.from([2, 1]) })).toBeNull();
  });
});
