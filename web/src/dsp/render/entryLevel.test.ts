import { describe, expect, it } from 'vitest';
import { audit, ENTRY_SHAPED_LEAST_SECONDS } from './audit';
import type { Rendered } from './engine';
import type { Channels } from './filters';
import { SAMPLE_RATE } from './script';
import { scriptFromJson } from './scriptJson';

// The entry level on cut-style moves (T-20261204-ce7f), as src/selecta/audit/checks.py reads it:
// tests/test_entry_level.py holds Python to the same scripts and numbers. A cut that thins A on
// purpose before B slams in (filter drop, drop swap, loop roll) carries `meta.entry_from`, where
// the thinning begins, and A's level is read before it.

type Point = [number, number];

function part(song: number, start: number, duration: number, gain: Point[], out0 = 0) {
  return {
    source: { song, role: 'mix' },
    window_origin: 0,
    facts: { gain_db: 0 },
    warp: { output: [out0, out0 + duration], source: [start, start + duration] },
    gain, low: [[0, 1]], mid: [[0, 1]], high: [[0, 1]],
    highpass: null, lowpass: null, echo: null, echo_send: null, wash: null, wash_send: null,
    render_from: null, render_until: null, follows_b: false,
  };
}

/** A cut at 6 s: A until it, B from it. */
const cut = (style = 'cut_on_one', meta: Record<string, unknown> = {}) =>
  scriptFromJson(JSON.stringify({
    schema: 1, facts_version: 1, style, duration: 10, overlap: [6, 6], expects_beats_aligned: false, quiet_allowed: 0, extras: [],
    meta: { cut: 6, ...meta },
    a: part(1, 30, 6.02, [[5.99, 1], [6.01, 0]]),
    b: part(2, 0, 4.0, [[5.98, 0], [6.0, 1]], 5.98),
  }));

/** A at `plain` until `shapedFrom`, thinned until the cut at 6 s, then B at `plain`. */
function levels(shapedFrom: number, seconds = 10, plain = 0.5, thinned = 0.1): Channels {
  const channel = Float32Array.from({ length: seconds * SAMPLE_RATE }, (_, index) => {
    const time = index / SAMPLE_RATE;
    return time >= shapedFrom && time < 6.0 ? thinned : plain;
  });
  return [channel, Float32Array.from(channel)];
}

function entry(script: ReturnType<typeof cut>, audio: Channels) {
  const rendered: Rendered = { script, audio, aDry: audio, bDry: audio, driftMs: { a: 0, b: 0, nudge: 0 }, nudgeSeconds: 0, implementation: 'test', truePeakDb: -3 };
  return audit(rendered).checks.find((item) => item.name === 'entry level')!;
}

describe('the entry level on a cut', () => {
  it('reads a plain cut either side of the cut', () => {
    expect(entry(cut(), levels(6.0)).value).toBeCloseTo(0, 6);
    const hot = levels(6.0);
    for (const channel of hot) for (let index = 6 * SAMPLE_RATE; index < channel.length; index += 1) channel[index] *= 10 ** (3 / 20);
    const found = entry(cut(), hot);
    expect(found.passed).toBe(false);
    expect(found.value).toBeCloseTo(3.0, 2);
  });

  it('reads a shaped exit before its shaping began', () => {
    const audio = levels(4.5);
    const thinned = entry(cut(), audio);
    // its last 3 s: half at 0.5, half thinned to 0.1
    expect(thinned.passed).toBe(false);
    expect(thinned.value).toBeCloseTo(20 * Math.log10(0.5 / Math.sqrt((0.5 ** 2 + 0.1 ** 2) / 2)), 2);
    expect(entry(cut('hp_tension_cut', { entry_from: 4.5 }), audio).value).toBeCloseTo(0, 6);
  });

  it('reads a short plain lead down to its least and no further', () => {
    const least = ENTRY_SHAPED_LEAST_SECONDS;
    const found = entry(cut('cut_on_one', { entry_from: least + 0.01 }), levels(least + 0.01));
    expect(found.detail).toBe('');
    expect(found.value).toBeCloseTo(0, 6);
    const short = entry(cut('cut_on_one', { entry_from: least - 0.01 }), levels(least - 0.01));
    expect(short.passed).toBe(true);
    expect(short.detail).toBe('too short');
  });

  it('ignores a mark after the overlap or one that is not a number', () => {
    const audio = levels(4.5);
    const plain = entry(cut(), audio).value;
    for (const meta of [{ entry_from: 7.0 }, { entry_from: true }, { entry_from: '4.5' }]) expect(entry(cut('cut_on_one', meta), audio).value).toBe(plain);
  });
});
