/** The audit's unjudged seam measures, ported (T-20261201-4fff), on the numbers
 * tests/test_seam_measures_port.py pins from the Python: the golden blend-8 script's overlap, each
 * side a kick and click every half second, B's a few milliseconds late, and the clip A at half
 * level up to the switch, then B. */
import { describe, expect, it } from 'vitest';
import fixture from '../golden/device-render/blend-8.json' with { type: 'json' };
import { kickLagMs, seamMeasures, switchStepLu } from './auditMeasures';
import type { Rendered } from './engine';
import { SAMPLE_RATE } from './script';
import { scriptFromDict } from './scriptJson';
import type { Channels } from './filters';
import { roundHalfEven } from './npy';

const script = scriptFromDict((fixture as { script: Record<string, unknown> }).script);

/** test_seam_measures_port.hits: float64 sums, then float32, the same in both channels. */
function hits(late: number, count: number): Channels {
  const out = new Float64Array(count);
  for (let start = 0.1; start < count / SAMPLE_RATE - 0.5 - 1e-9; start += 0.5) {
    const from = start + late;
    for (let index = Math.max(0, Math.ceil(from * SAMPLE_RATE)); index < count; index += 1) {
      const since = index / SAMPLE_RATE - from;
      out[index] += Math.exp(-since / 0.04) * (0.8 * Math.sin(2 * Math.PI * 60 * since) + 0.2 * Math.sin(2 * Math.PI * 2000 * since));
    }
  }
  const channel = Float32Array.from(out);
  return [channel, Float32Array.from(channel)];
}

function rendered(late: number): Rendered {
  const count = roundHalfEven(script.duration * SAMPLE_RATE);
  const a = hits(0, count);
  const b = hits(late, count);
  const switchAt = Math.trunc(script.overlap[1] * SAMPLE_RATE);
  const clip = a.map((channel, c) => Float32Array.from(channel, (value, index) => (index < switchAt ? value * 0.5 : b[c][index])));
  return { script, audio: clip, aDry: a, bDry: b, driftMs: { a: 0, b: 0, nudge: 0 }, nudgeSeconds: 0, implementation: 'test', truePeakDb: -3 };
}

describe('the seam measures the audit keeps', () => {
  it('reads how late B’s kicks land, as the Python does', () => {
    expect(kickLagMs(rendered(0))).toBe(0);
    expect(kickLagMs(rendered(0.0127))).toBe(12.8);
    expect(kickLagMs(rendered(-0.03))).toBeCloseTo(-30, 0);
  }, 60_000);

  it('reads the level step at the overlap’s end, as the Python does', () => {
    expect(switchStepLu(rendered(0.0127))).toBe(6.02);
  }, 60_000);

  it('keeps both under the Desktop’s names on a beatmatched seam', () => {
    expect(seamMeasures(rendered(0.0127))).toEqual({ 'kick lag ms': 12.8, 'switch step lu': 6.02 });
  }, 60_000);
});
