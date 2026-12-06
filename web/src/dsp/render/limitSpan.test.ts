import { describe, expect, it } from 'vitest';
import { inContext, type Rendered, renderScript, type SourceProvider } from './engine';
import { governed, holdSamples, joinSamples, limitSamples, limitSpan } from './limitSpan';
import { limit, limitMeasured, truePeaks } from './peakLimit';
import { SAMPLE_RATE } from './script';
import { scriptFromJson } from './scriptJson';
import { wsolaStretcher } from './warpStretch';

// The clip limiter acts only where a clip mixes (audit C12): src/selecta/render/limit_span.py,
// whose tests (tests/test_drop_lift.py) read the same two scripts and expect the same spans.

type Point = [number, number];

function part(song: number, start: number, duration: number, gain: Point[], out0 = 0, extra: Record<string, unknown> = {}) {
  return {
    source: { song, role: 'mix' },
    window_origin: 0,
    facts: { gain_db: -3 },
    warp: { output: [out0, out0 + duration], source: [start, start + duration] },
    gain, low: [[0, 1]], mid: [[0, 1]], high: [[0, 1]],
    highpass: null, lowpass: null, echo: null, echo_send: null, wash: null, wash_send: null,
    render_from: null, render_until: null, follows_b: false,
    ...extra,
  };
}

const script = (fields: Record<string, unknown>) =>
  scriptFromJson(JSON.stringify({ schema: 1, facts_version: 1, expects_beats_aligned: false, quiet_allowed: 0, extras: [], meta: {}, ...fields }));

const BLEND = {
  style: 'bass_swap_blend', duration: 10, overlap: [2, 6],
  a: part(1, 30, 6.05, [[2, 1], [6, 0]]),
  b: part(2, 0, 8.05, [[1.95, 0], [2, 0], [4, 1]], 1.95),
};
const ECHO = {
  style: 'echo_out', duration: 14, overlap: [6, 6.02],
  a: part(1, 30, 6.05, [[5.995, 1], [6.02, 0]], 0, {
    echo: { delay_seconds: 0.5, feedback: 0.6, wet: 0.35, return_highpass_hz: 250, damp_lowpass_hz: 6000 },
    echo_send: [[4.98, 0], [5, 1], [6, 1], [6.02, 0]],
  }),
  b: part(2, 0, 8, [[6, 0], [6.02, 1]], 6),
};

const CEILING = 10 ** (-1.1 / 20);

/** A 997 Hz tone at 0.97 in both channels: over the ceiling everywhere. */
function loudTone(seconds: number): Float32Array[] {
  const tone = Float32Array.from({ length: seconds * SAMPLE_RATE }, (_, index) => 0.97 * Math.sin((2 * Math.PI * 997 * index) / SAMPLE_RATE));
  return [tone, Float32Array.from(tone)];
}

const largest = (values: Float32Array, from: number, to: number) => values.subarray(from, to).reduce((most, value) => Math.max(most, value), 0);

describe('limitSpan', () => {
  it('is where two songs sound and where the tails ring, as Python finds it', () => {
    const [lo, hi] = limitSpan(script(BLEND)) ?? [NaN, NaN];
    expect(lo).toBeCloseTo(1.9, 9);
    expect(hi).toBeCloseTo(6.1, 9);
    // seven repeats of a 0.5 s echo above 1%, after a send that ends at 6.02
    const [from, to] = limitSpan(script(ECHO)) ?? [NaN, NaN];
    expect(from).toBeCloseTo(4.93, 9);
    expect(to).toBeCloseTo(9.57, 9);
  });

  it('governs the span less the eased edges', () => {
    const count = 10 * SAMPLE_RATE;
    expect(governed(script(BLEND), count)).toEqual(limitSamples(script(BLEND), count));
    expect(governed(script({ ...BLEND, overlap: [0, 10] }), count)[0]).toBe(joinSamples() + holdSamples());
  });
});

describe('limit with a span', () => {
  const audio = loudTone(6);
  const count = audio[0].length;
  const hold = holdSamples();
  const edge = joinSamples();

  it('leaves the clip outside the span as it is and holds the span to the ceiling', () => {
    const span: [number, number] = [2 * SAMPLE_RATE, 4 * SAMPLE_RATE];
    const out = limit(audio, -1.1, 80, { span, edge });
    expect(out[0].subarray(0, span[0] - hold)).toEqual(audio[0].subarray(0, span[0] - hold));
    expect(out[1].subarray(span[1] + hold)).toEqual(audio[1].subarray(span[1] + hold));
    expect(largest(truePeaks(out, span[0], span[1]), span[0], span[1])).toBeLessThanOrEqual(CEILING * 1.001);
  }, 60_000);

  it('keeps the gain exactly 1 on the joins when the span reaches the clip ends, and measures what it returns', () => {
    const { audio: out, peaks } = limitMeasured(audio, -1.1, 80, { span: [0, count], edge });
    expect(out[0].subarray(0, edge)).toEqual(audio[0].subarray(0, edge));
    expect(out[0].subarray(count - edge)).toEqual(audio[0].subarray(count - edge));
    const middle: [number, number] = [edge + hold, count - edge - hold];
    expect(largest(peaks, ...middle)).toBeLessThanOrEqual(CEILING * 1.001);
    // the envelope handed to the audit is the returned clip's own
    const again = truePeaks(out, middle[0], middle[0] + 4096);
    expect(peaks.subarray(middle[0], middle[0] + 4096)).toEqual(again.subarray(middle[0], middle[0] + 4096));
  }, 60_000);
});

describe('the clip in context (render.limit_span_everywhere, T-20261204-49de)', () => {
  // two songs of a tone loud enough, at their -3 dB, for the limiter to act on them
  const songs = loudTone(40).map((channel) => channel.map((value) => value * 2));
  const provider: SourceProvider = { samples: () => ({ channels: songs, sampleRate: SAMPLE_RATE }) };
  const blend = script(BLEND);
  const clip = loudTone(10).map((channel) => channel.map((value) => value * 0.5));
  const rendered: Rendered = { script: blend, audio: clip, aDry: clip, bDry: clip, driftMs: { a: 0, b: 0, nudge: 0 }, nudgeSeconds: 0, implementation: 'test', truePeakDb: -7 };

  it('joins the songs to the clip as the player does, limiting nothing again, when asked to', () => {
    const played = inContext(rendered, 3, 3, provider, { asPlayed: true });
    const at = Math.round(played.clipAt * SAMPLE_RATE);
    const seam = Math.trunc(0.03 * SAMPLE_RATE);
    const gain = 10 ** (-3 / 20);
    // A as it plays before the clip (its facts' gain), the clip as rendered after the join
    for (const index of [0, 1000, at - 1]) expect(played.audio[0][index]).toBeCloseTo(songs[0][30 * SAMPLE_RATE - 3 * SAMPLE_RATE + index] * gain, 6);
    expect(played.audio[0].subarray(at + seam, at + clip[0].length - seam)).toEqual(clip[0].subarray(seam, clip[0].length - seam));
    // limited whole, as before, the songs' own peaks come down
    const whole = inContext(rendered, 3, 3, provider);
    expect(largest(whole.audio[0], 0, at)).toBeLessThan(largest(played.audio[0], 0, at));
  }, 60_000);
});

describe('the span reaches past the echo tail, measured (T-20261204-2b28)', () => {
  it('ends the pad past the last repeat, as tests/test_limit_span_tails.py measures in Python', () => {
    const songs = loudTone(40);
    const provider: SourceProvider = { samples: () => ({ channels: songs, sampleRate: SAMPLE_RATE }) };
    const echo = script(ECHO);
    const seen: { tails?: Float32Array[] } = {};
    const result = renderScript(echo, provider, wsolaStretcher, { onStage: (name, audio) => { if (name === 'tails_a') seen.tails = audio; } });
    expect(result.status).toBe('ready');
    const [left, right] = seen.tails!;
    const level = left.map((value, index) => Math.max(Math.abs(value), Math.abs(right[index])));
    const floor = level.reduce((most, value) => Math.max(most, value), 0) * 10 ** (-100 / 20);
    let last = -1;
    level.forEach((value, index) => { if (value > floor) last = index; });
    // the repeats above 1% times the delay are the tail itself; the 50 ms pad covers the ringing
    const [, end] = limitSamples(echo, level.length);
    expect(last).toBeLessThan(end);
    expect((end - last) / SAMPLE_RATE).toBeCloseTo(0.05, 2);
  }, 60_000);
});
