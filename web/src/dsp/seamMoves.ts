/** The browser's EQ and filter moves for scripted seams (ADR-0459 Tier 1, BF-0459-04).
 *
 * The reference engine (`src/selecta/render/dsp.py`) splits a song into three zero-phase bands
 * that sum back to the input exactly: low is a 2nd-order Butterworth low-pass at 200 Hz run forwards
 * and backwards (`sosfiltfilt`, so its magnitude is the Butterworth's squared and its phase zero),
 * high is the input less the same at 2,500 Hz, mid the rest; each band is scaled by its curve. A
 * live browser graph cannot run a filter backwards, so this is the closest Web Audio can make, under
 * its own id (engine audit D17):
 *  - the bands are a Linkwitz-Riley crossover at the same two points: each split is two Butterworth
 *    biquads in a row, whose magnitude is exactly the reference's squared Butterworth. Low is the
 *    200 Hz low-pass pair (then a 2,500 Hz all-pass, so it stays in phase with the rest), mid and
 *    high split what is above 200 Hz at 2,500 Hz. A Linkwitz-Riley pair's two halves are in phase
 *    with each other, so scaling a band changes the sum's magnitude exactly as the reference's
 *    zero-phase bands do; the only differences left are a phase turn the whole song shares (an
 *    all-pass at 200 Hz and at 2,500 Hz) and the high band also losing what sits under 200 Hz, both
 *    measured in seamMoves.test.ts;
 *  - a band's gain is linear, as the reference's curve is (1 untouched, 0 removed exactly);
 *  - the highpass and lowpass sweep exponentially in frequency and linearly in time, as the
 *    reference `sweep` curve does, each two Butterworth biquads in a row so their slope is the
 *    reference's forwards-and-backwards one. Outside a sweep the highpass rests at 0 Hz and the
 *    lowpass at Nyquist, where the Web Audio biquads are defined to pass everything.
 * Untouched, the chain is that shared all-pass and nothing else. A clip made ahead plays through the
 * same all-pass (`makePhaseMatch`), so the joins between native songs and a clip line up.
 * Whether any of this "sounds right" is the owner's listening pass, never this file's claim.
 */

import type { SeamEvent } from './seams';

export const SEAM_MOVES_IMPLEMENTATION = 'crossover-seam-moves-v2';
export const LOW_SPLIT_HZ = 200;
export const HIGH_SPLIT_HZ = 2500;
/** A Butterworth biquad's Q: linear for the all-pass, in decibels for Web Audio's low- and
 * high-pass (whose Q the specification reads in dB). */
export const BUTTERWORTH_Q = Math.SQRT1_2;
export const BUTTERWORTH_Q_DB = 20 * Math.log10(Math.SQRT1_2);
const MIN_SWEEP_HZ = 10;

/** One layer's move chain: source -> input -> three bands (each its gain) -> highpass pair ->
 * lowpass pair -> output. */
export type MovesChain = {
  input: AudioNode;
  output: AudioNode;
  low: GainNode;
  mid: GainNode;
  high: GainNode;
  highpass: readonly BiquadFilterNode[];
  lowpass: readonly BiquadFilterNode[];
  dispose(): void;
};

/** Whether this context can build the move chain at all. */
export function canMakeMoves(context: BaseAudioContext): boolean {
  return typeof (context as Partial<BaseAudioContext>).createBiquadFilter === 'function';
}

function biquad(context: BaseAudioContext, type: BiquadFilterType, frequency: number): BiquadFilterNode {
  const node = context.createBiquadFilter();
  node.type = type;
  node.frequency.value = frequency;
  node.Q.value = type === 'allpass' ? BUTTERWORTH_Q : BUTTERWORTH_Q_DB;
  node.gain.value = 0;
  return node;
}

/** Nodes in a row, the first's input to the last's output. */
function inRow(nodes: readonly AudioNode[]): void {
  for (let at = 1; at < nodes.length; at += 1) nodes[at - 1].connect(nodes[at]);
}

/** A neutral chain: magnitude untouched (the crossover's shared all-pass) until a move is
 * scheduled. */
export function makeMovesChain(context: BaseAudioContext): MovesChain {
  const nyquist = context.sampleRate / 2;
  const input = context.createGain();
  const lowSplit = [biquad(context, 'lowpass', LOW_SPLIT_HZ), biquad(context, 'lowpass', LOW_SPLIT_HZ), biquad(context, 'allpass', HIGH_SPLIT_HZ)];
  const above = [biquad(context, 'highpass', LOW_SPLIT_HZ), biquad(context, 'highpass', LOW_SPLIT_HZ)];
  const midSplit = [biquad(context, 'lowpass', HIGH_SPLIT_HZ), biquad(context, 'lowpass', HIGH_SPLIT_HZ)];
  const highSplit = [biquad(context, 'highpass', HIGH_SPLIT_HZ), biquad(context, 'highpass', HIGH_SPLIT_HZ)];
  const low = context.createGain();
  const mid = context.createGain();
  const high = context.createGain();
  const sum = context.createGain();
  const highpass = [biquad(context, 'highpass', 0), biquad(context, 'highpass', 0)];
  const lowpass = [biquad(context, 'lowpass', nyquist), biquad(context, 'lowpass', nyquist)];
  input.connect(lowSplit[0]);
  input.connect(above[0]);
  inRow([...lowSplit, low, sum]);
  inRow(above);
  above[1].connect(midSplit[0]);
  above[1].connect(highSplit[0]);
  inRow([...midSplit, mid, sum]);
  inRow([...highSplit, high, sum]);
  inRow([sum, ...highpass, ...lowpass]);
  const nodes: AudioNode[] = [input, ...lowSplit, ...above, ...midSplit, ...highSplit, low, mid, high, sum, ...highpass, ...lowpass];
  return {
    input,
    output: lowpass[1],
    low, mid, high, highpass, lowpass,
    dispose() {
      for (const node of nodes) node.disconnect();
    },
  };
}

/** The all-pass an untouched chain is (200 Hz, then 2,500 Hz), for audio that joins a song
 * played through its chain without one of its own: a clip made ahead. */
export function makePhaseMatch(context: BaseAudioContext): { input: AudioNode; output: AudioNode; dispose(): void } {
  const first = biquad(context, 'allpass', LOW_SPLIT_HZ);
  const second = biquad(context, 'allpass', HIGH_SPLIT_HZ);
  first.connect(second);
  return { input: first, output: second, dispose() { first.disconnect(); second.disconnect(); } };
}

/** Write one deck's 'eq' and 'filter' events onto its chain. `base` turns schedule times
 * (the outgoing song's own timeline) into context time. A band's gain ramps linearly between its
 * points, as the reference's curve is interpolated. */
export function applyMoves(chain: MovesChain, events: readonly SeamEvent[], base: number, nyquist: number): void {
  const at = (time: number) => Math.max(0, base + time);
  const bands = { low: chain.low, mid: chain.mid, high: chain.high } as const;
  for (const band of ['low', 'mid', 'high'] as const) {
    const points = events
      .filter((event) => event.kind === 'eq' && event.band === band && event.value !== undefined)
      .sort((left, right) => left.at - right.at);
    points.forEach((event, index) => {
      const param = bands[band].gain;
      const value = Math.max(0, event.value as number);
      if (index === 0) param.setValueAtTime(value, at(event.at));
      else param.linearRampToValueAtTime(value, at(event.at));
    });
  }
  for (const filter of ['highpass', 'lowpass'] as const) {
    const points = events
      .filter((event) => event.kind === 'filter' && event.filter === filter && event.hz !== undefined)
      .sort((left, right) => left.at - right.at);
    if (!points.length) continue;
    for (const node of chain[filter]) {
      const param = node.frequency;
      points.forEach((event, index) => {
        const hz = Math.min(Math.max(event.hz as number, MIN_SWEEP_HZ), nyquist);
        if (index === 0) param.setValueAtTime(hz, at(event.at));
        else param.exponentialRampToValueAtTime(hz, at(event.at));
      });
      // after the sweep the filter rests where it passes everything again
      const last = points[points.length - 1].at;
      param.setValueAtTime(filter === 'highpass' ? 0 : nyquist, at(last) + 0.05);
    }
  }
}

/** One biquad's magnitude at `hz`, from the Audio EQ Cookbook as the Web Audio specification
 * writes it (low- and high-pass Q in dB, all-pass Q linear). */
export function biquadMagnitude(type: 'lowpass' | 'highpass' | 'allpass', f0: number, hz: number, rate: number): number {
  return Math.hypot(...biquadResponse(type, f0, hz, rate));
}

/** One biquad's complex response at `hz`, [real, imaginary]. */
export function biquadResponse(type: 'lowpass' | 'highpass' | 'allpass', f0: number, hz: number, rate: number): [number, number] {
  const w0 = (2 * Math.PI * f0) / rate;
  const q = type === 'allpass' ? BUTTERWORTH_Q : 10 ** (BUTTERWORTH_Q_DB / 20);
  const alpha = Math.sin(w0) / (2 * q);
  const cos = Math.cos(w0);
  const b = type === 'lowpass' ? [(1 - cos) / 2, 1 - cos, (1 - cos) / 2]
    : type === 'highpass' ? [(1 + cos) / 2, -(1 + cos), (1 + cos) / 2]
      : [1 - alpha, -2 * cos, 1 + alpha];
  const a = [1 + alpha, -2 * cos, 1 - alpha];
  const w = (2 * Math.PI * hz) / rate;
  const poly = (c: number[]): [number, number] => [c[0] + c[1] * Math.cos(w) + c[2] * Math.cos(2 * w), -(c[1] * Math.sin(w) + c[2] * Math.sin(2 * w))];
  const [nr, ni] = poly(b);
  const [dr, di] = poly(a);
  const d = dr * dr + di * di;
  return [(nr * dr + ni * di) / d, (ni * dr - nr * di) / d];
}

const times = (one: [number, number], two: [number, number]): [number, number] => [one[0] * two[0] - one[1] * two[1], one[0] * two[1] + one[1] * two[0]];

/** The live chain's magnitude at `hz` for band gains `l`, `m`, `h` (no sweep), from the same
 * biquads the chain is built of. */
export function liveBandMagnitude(gains: { low: number; mid: number; high: number }, hz: number, rate: number): number {
  const lp = (f0: number) => times(biquadResponse('lowpass', f0, hz, rate), biquadResponse('lowpass', f0, hz, rate));
  const hp = (f0: number) => times(biquadResponse('highpass', f0, hz, rate), biquadResponse('highpass', f0, hz, rate));
  const low = times(lp(LOW_SPLIT_HZ), biquadResponse('allpass', HIGH_SPLIT_HZ, hz, rate));
  const above = hp(LOW_SPLIT_HZ);
  const mid = times(above, lp(HIGH_SPLIT_HZ));
  const high = times(above, hp(HIGH_SPLIT_HZ));
  return Math.hypot(
    gains.low * low[0] + gains.mid * mid[0] + gains.high * high[0],
    gains.low * low[1] + gains.mid * mid[1] + gains.high * high[1],
  );
}

/** The reference's magnitude at `hz` for the same gains: its bands are zero-phase, so they add as
 * real numbers (`low = |H_200|^2`, `high = 1 - |H_2500|^2`, `mid = 1 - low - high`). */
export function renderBandMagnitude(gains: { low: number; mid: number; high: number }, hz: number, rate: number): number {
  const low = biquadMagnitude('lowpass', LOW_SPLIT_HZ, hz, rate) ** 2;
  const high = 1 - biquadMagnitude('lowpass', HIGH_SPLIT_HZ, hz, rate) ** 2;
  return Math.abs(gains.low * low + gains.mid * (1 - low - high) + gains.high * high);
}

/** Write deck A's 'rate' events onto its playing sources: the vinyl brake's speed falling with its
 * pitch, as `render/dsp.py vinyl_brake` reads the song (1 - 0.92 u^2 over the brake). Every source
 * that may be playing A's seam is given it (an edited song plays its later spans from their own
 * sources), and a source that has stopped ignores it. `playbackRate` is a k-rate parameter, so the
 * speed moves every 128 samples (2.9 ms at 44.1 kHz). */
export function applyRate(sources: readonly AudioBufferSourceNode[], events: readonly SeamEvent[], base: number): void {
  const points = events.filter((event) => event.kind === 'rate' && event.value !== undefined).sort((left, right) => left.at - right.at);
  if (!points.length) return;
  for (const source of sources) {
    const param = source.playbackRate;
    if (!param) continue;
    points.forEach((event, index) => {
      const at = Math.max(0, base + event.at);
      const value = Math.min(1, Math.max(MIN_RATE, event.value as number));
      if (index === 0) param.setValueAtTime(value, at);
      else param.linearRampToValueAtTime(value, at);
    });
  }
}

/** The slowest a brake reads the song: `dsp.vinyl_brake` ends at 0.08 of its speed. */
export const MIN_RATE = 0.08;
/** `dsp.vinyl_brake`: the speed at share `u` of the brake. */
export const brakeSpeed = (u: number): number => 1 - 0.92 * Math.min(1, Math.max(0, u)) ** 2;
