import { describe, expect, it } from 'vitest';
import { neededStretcher, type RenderSeamRequest } from '../workers/renderWorker';
import { SIGNALSMITH_WARP_ID } from './ids';
import { SAMPLE_RATE } from './script';
import { loadWarpStretcher, stretchedLength } from './warpSignalsmith';
import { wsolaStretcher } from './warpStretch';

// Signalsmith Stretch as the device's warp stretcher (engine audit D16, render.device_stretch):
// as long as the warp says to the sample, and each click where the warp puts it.

const stretcher = await loadWarpStretcher();

/** A click every half second, 4 ms of decaying tone, for `seconds`. */
function clicks(seconds: number): { audio: Float32Array; at: number[] } {
  const audio = new Float32Array(Math.round(seconds * SAMPLE_RATE));
  const at: number[] = [];
  for (let start = 0.25; start < seconds - 0.1; start += 0.5) {
    const first = Math.round(start * SAMPLE_RATE);
    at.push(first);
    for (let n = 0; n < 0.004 * SAMPLE_RATE; n += 1) audio[first + n] = 0.8 * Math.exp(-n / 40) * Math.sin((2 * Math.PI * 2000 * n) / SAMPLE_RATE);
  }
  return { audio, at };
}

/** Where each click lands: the loudest sample within 60 ms of where it should be. */
function landed(audio: Float32Array, expected: number[]): number[] {
  const reach = Math.round(0.06 * SAMPLE_RATE);
  return expected.map((at) => {
    let best = at;
    for (let n = Math.max(0, at - reach); n < Math.min(audio.length, at + reach); n += 1) if (Math.abs(audio[n]) > Math.abs(audio[best])) best = n;
    return best;
  });
}

describe('Signalsmith Stretch for device warps', () => {
  it('loads and proves itself here', () => {
    expect(stretcher?.id).toBe(SIGNALSMITH_WARP_ID);
  });

  it('is exactly as long as the warp says, piece by piece', () => {
    const { audio } = clicks(6);
    for (const pieces of [{ starts: [0], ratios: [1.25] }, { starts: [0], ratios: [0.8] }, { starts: [0, audio.length / 2], ratios: [1.06, 0.94] }]) {
      const result = stretcher!.stretch([audio, audio], SAMPLE_RATE, pieces);
      if (!Array.isArray(result)) throw new Error('unsupported');
      expect(result).toHaveLength(2);
      expect(result[0].length).toBe(stretchedLength(pieces, audio.length));
      expect(result[0].every(Number.isFinite)).toBe(true);
    }
  });

  it('lands each click where the warp puts it, within a few milliseconds', () => {
    const { audio, at } = clicks(8);
    const ratio = 1.06;
    const result = stretcher!.stretch([audio], SAMPLE_RATE, { starts: [0], ratios: [ratio] });
    if (!Array.isArray(result)) throw new Error('unsupported');
    const expected = at.map((sample) => Math.round(sample / ratio));
    const offsets = landed(result[0], expected).map((found, index) => Math.abs(found - expected[index]) / SAMPLE_RATE * 1000);
    const sorted = [...offsets].sort((one, two) => one - two);
    // the median click within 5 ms before stretch_to_warp removes what drift is left
    expect(sorted[sorted.length >> 1]).toBeLessThanOrEqual(5);
  });

  it('is chosen only when the page asks for it, and falls back to WSOLA when it cannot load', async () => {
    const request = (stretch?: 'signalsmith'): RenderSeamRequest => ({ id: 1, task: 'renderSeam', script: '{}', sources: [], enabled: true, ...(stretch ? { stretch } : {}) });
    expect(await neededStretcher(request())).toBe(wsolaStretcher);
    expect((await neededStretcher(request('signalsmith'))).id).toBe(SIGNALSMITH_WARP_ID);
    expect(await neededStretcher(request('signalsmith'), async () => null)).toBe(wsolaStretcher);
    expect(await neededStretcher(request('signalsmith'), async () => { throw new Error('no wasm'); })).toBe(wsolaStretcher);
    expect(await neededStretcher({ ...request('signalsmith'), enabled: false })).toBe(wsolaStretcher);
  });
});
