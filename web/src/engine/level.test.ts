import { describe, expect, it, vi } from 'vitest';
import { analyse } from '../dsp/workers/analysisWorker';
import { createLevels, GAIN_RANGE_DB, gainDb, linear, PEAK_CEILING_DB, TARGET_LUFS } from './level';

const buffer = (channels: Float32Array[], sampleRate = 44100) => ({
  numberOfChannels: channels.length,
  sampleRate,
  getChannelData: (channel: number) => channels[channel],
}) as unknown as AudioBuffer;

describe('song level (cloud.seam_lead)', () => {
  it('uses local mode’s rule: toward -14 LUFS, held back by the song’s own peak', () => {
    // a loud master comes down to the target
    expect(gainDb(-8, -0.2)).toBeCloseTo(TARGET_LUFS - -8);
    // a quiet song is raised only as far as its peak allows
    expect(gainDb(-20, -3)).toBeCloseTo(PEAK_CEILING_DB - -3);
    // silence, or a measurement that failed, changes nothing
    expect(gainDb(-Infinity, -90)).toBe(0);
    expect(gainDb(NaN, NaN)).toBe(0);
    expect(linear(0)).toBe(1);
  });

  it('plays every song by Python’s one rule (T-20261204-c3e4)', () => {
    // the same rows as tests/test_level_rule.py: [loudness LUFS, sample peak dB, level dB]
    const rule: [number, number, number][] = [
      [-8, -0.2, -6], [-20, -3, 2], [-30, -20, 16], [-70, -50, 24], [60, 70, -60],
      // silence, as Python's features.loudness measures it, is left where it is
      [-Infinity, -120, 0], [-Infinity, -90, 0], [-Infinity, -Infinity, 0],
      [NaN, -3, 0], [-20, NaN, 0], [NaN, NaN, 0], [-14, Infinity, 0],
    ];
    for (const [lufs, peak, level] of rule) expect(gainDb(lufs, peak), `${lufs} LUFS, ${peak} dB`).toBeCloseTo(level, 9);
  });

  it('holds every level inside the range Python holds it to (C16)', () => {
    expect(GAIN_RANGE_DB).toEqual([-60, 24]);
    // a near-silent file with a quiet peak is raised 24 dB at most, never its whole distance
    expect(gainDb(-70, -50)).toBe(24);
    // and a pathological loud reading is lowered 60 dB at most
    expect(gainDb(60, 70)).toBe(-60);
    // inside the range the rule is unchanged
    expect(gainDb(-30, -20)).toBeCloseTo(16);
    expect(gainDb(-14, Number.POSITIVE_INFINITY)).toBe(0);
  });

  it('measures a song once, from copies, and plays an unmeasurable song at 1', async () => {
    const left = new Float32Array([0.1, -0.1]);
    const measure = vi.fn(async (channels: Float32Array[]) => {
      // the playing buffer’s own data is never handed over
      expect(channels[0]).not.toBe(left);
      return { lufs: -8, peakDb: -0.2 };
    });
    const levels = createLevels(measure);
    const song = buffer([left]);
    expect(await levels.of(song)).toBeCloseTo(linear(-6));
    expect(await levels.of(song)).toBeCloseTo(linear(-6));
    expect(measure).toHaveBeenCalledTimes(1);

    const failing = createLevels(async () => { throw new Error('worker gone'); });
    expect(await failing.of(buffer([left]))).toBe(1);
    levels.dispose();
    expect(await levels.of(buffer([left]))).toBe(1);
  });

  it('the analysis worker answers loudness and peak for the channels it is given', () => {
    const rate = 44100;
    const tone = new Float32Array(rate * 2);
    for (let index = 0; index < tone.length; index += 1) tone[index] = 0.5 * Math.sin((2 * Math.PI * 1000 * index) / rate);
    const answer = analyse({ id: 1, sampleRate: rate, pcm: new Float32Array(0), tasks: ['loudness'], channels: [tone, tone.slice()] });
    expect(answer.error).toBeUndefined();
    expect(answer.peakDb).toBeCloseTo(20 * Math.log10(0.5), 1);
    // a full-scale 1 kHz sine on both channels reads about 0 LUFS, so half scale is about -6
    expect(answer.lufs).toBeGreaterThan(-7.5);
    expect(answer.lufs).toBeLessThan(-5);
  });
});
