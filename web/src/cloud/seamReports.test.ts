import { describe, expect, it } from 'vitest';
import { variationOf, type MadeSeam } from '../dsp/render/seamMaker';
import type { CandidatesAnswer } from './deviceStudio';
import { clipHash, seamKey, seamReport } from './seamReports';

describe('seam keys and clip hashes', () => {
  it('works out the key the account does (seams_routes.device_seam_key)', async () => {
    // the same values tests/test_cloud_brain_seams.py pins on the server's side
    expect(await seamKey(1, 2, 'a'.repeat(64), 2)).toBe('beba0e3e932a76417d57');
    expect(await seamKey(7, 3, 'b'.repeat(64), 'fallback')).toBe('5f3fe31dad1a7256eb34');
  });

  it('names a clip by its samples: the same clip the same hash, another clip another', async () => {
    const one = [new Float32Array([0, 0.5, -0.5]), new Float32Array([1, 0, 0])];
    const same = [new Float32Array([0, 0.5, -0.5]), new Float32Array([1, 0, 0])];
    const other = [new Float32Array([0, 0.5, -0.5]), new Float32Array([1, 0, 0.25])];
    expect(await clipHash(one)).toBe(await clipHash(same));
    expect(await clipHash(one)).not.toBe(await clipHash(other));
    expect(await clipHash(one)).toMatch(/^[0-9a-f]{64}$/);
  });
});

describe('the report names the variation the clip was made with (T-20261204-9482)', () => {
  const made = (variation?: string) => ({
    status: 'clip',
    rendered: { channels: [new Float32Array(48)], sampleRate: 48_000, aStartSample: 0, bEndSample: 48 },
    move: 'backspin', option: 0, facts: { passed: true, failures: [] }, passed: true, nearMiss: false,
    fellBack: false, beatsAligned: false, attempts: [], tookMs: 1, implementation: 'device-render-1',
    ...(variation ? { variation } : {}),
  }) as unknown as MadeSeam;
  const answer = { fingerprint: 'c'.repeat(64), options: [{ index: 0, option: { move: 'backspin', bars: 0, exit_cue: [8, 16, 'phrase', 1, 0], entry_cue: [4, 8, 'phrase', 1, 0] } }] } as unknown as CandidatesAnswer;

  it('reads the name from the script and sends it only when there is one', async () => {
    expect(variationOf({ variations: { backspin: { name: 'one-gentle-dragged-on-the-one', words: 'dragged' } } }, 'backspin')).toBe('one-gentle-dragged-on-the-one');
    expect(variationOf({ variations: { echo_out: { name: 'x' } } }, 'backspin')).toBeUndefined();
    expect(variationOf({}, 'backspin')).toBeUndefined();
    expect((await seamReport(made('standard'), { a: 1, b: 2 }, answer, 'device-1')).variation).toBe('standard');
    expect(await seamReport(made(), { a: 1, b: 2 }, answer, 'device-1')).not.toHaveProperty('variation');
  });
});

describe('the report carries the audit’s unjudged measures (T-20261201-4fff)', () => {
  const made = (measures?: Record<string, number>) => ({
    status: 'clip',
    rendered: { channels: [new Float32Array(48)], sampleRate: 48_000, aStartSample: 0, bEndSample: 48 },
    move: 'bass_swap_blend', option: 0, facts: { passed: true, failures: [] }, passed: true, nearMiss: false,
    fellBack: false, beatsAligned: true, attempts: [], tookMs: 1, implementation: 'device-render-1',
    ...(measures ? { measures } : {}),
  }) as unknown as MadeSeam;
  const answer = { fingerprint: 'c'.repeat(64), options: [{ index: 0, option: { move: 'bass_swap_blend', bars: 8, exit_cue: [8, 16, 'phrase', 1, 0], entry_cue: [4, 8, 'phrase', 1, 0] } }] } as unknown as CandidatesAnswer;

  it('sends kick lag and switch step as the account keeps them, and nothing when there are none', async () => {
    const measures = { 'kick lag ms': 4.2, 'switch step lu': -0.7 };
    expect((await seamReport(made(measures), { a: 1, b: 2 }, answer, 'device-1')).measures).toEqual(measures);
    expect(await seamReport(made({}), { a: 1, b: 2 }, answer, 'device-1')).not.toHaveProperty('measures');
    expect(await seamReport(made(), { a: 1, b: 2 }, answer, 'device-1')).not.toHaveProperty('measures');
  });
});
