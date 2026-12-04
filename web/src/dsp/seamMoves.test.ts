import { describe, expect, it } from 'vitest';
import { buildGraph } from '../engine/graph';
import { createScheduler, LoadedTrack, SeamProvider } from '../engine/scheduler';
import { createEngineStore } from '../engine/state';
import { bufferOfSeconds, FakeAudioContext, FakeAudioParam, FakeNode, manualTimers, settle } from '../engine/testAudio';
import { lowpassSection } from './render/filters';
import {
  applyMoves, applyRate, biquadMagnitude, brakeSpeed, MIN_RATE, BUTTERWORTH_Q, BUTTERWORTH_Q_DB, canMakeMoves, HIGH_SPLIT_HZ, liveBandMagnitude, LOW_SPLIT_HZ, makeMovesChain,
  makePhaseMatch, renderBandMagnitude,
} from './seamMoves';
import { scriptSeam } from './seamScript';
import type { TrackTiming } from './seams';

class Param extends FakeAudioParam {
  exponentialRampToValueAtTime(value: number, at: number) {
    this.value = value;
    this.events.push({ type: 'ramp', value, at });
    return this;
  }
}

class FakeBiquad extends FakeNode {
  type = 'lowpass';
  readonly frequency = new Param();
  readonly gain = new Param();
  readonly Q = new Param();
}

class MovesContext extends FakeAudioContext {
  readonly biquads: FakeBiquad[] = [];
  createBiquadFilter() {
    const made = new FakeBiquad();
    this.biquads.push(made);
    return made;
  }
}

const asContext = (context: FakeAudioContext) => context as unknown as BaseAudioContext;

const CHAIN_BIQUADS = 13;

describe('the seam move chain', () => {
  it('starts as a Linkwitz-Riley crossover at the reference split points, bands at 1, filters open', () => {
    const context = new MovesContext();
    expect(canMakeMoves(asContext(context))).toBe(true);
    expect(canMakeMoves(asContext(new FakeAudioContext()))).toBe(false);
    const chain = makeMovesChain(asContext(context));
    expect(context.biquads).toHaveLength(CHAIN_BIQUADS);
    const shape = context.biquads.map((made) => [made.type, made.frequency.value]);
    expect(shape).toEqual([
      ['lowpass', LOW_SPLIT_HZ], ['lowpass', LOW_SPLIT_HZ], ['allpass', HIGH_SPLIT_HZ],
      ['highpass', LOW_SPLIT_HZ], ['highpass', LOW_SPLIT_HZ],
      ['lowpass', HIGH_SPLIT_HZ], ['lowpass', HIGH_SPLIT_HZ],
      ['highpass', HIGH_SPLIT_HZ], ['highpass', HIGH_SPLIT_HZ],
      ['highpass', 0], ['highpass', 0],
      ['lowpass', context.sampleRate / 2], ['lowpass', context.sampleRate / 2],
    ]);
    // Butterworth sections: Q in dB for the low- and high-pass, linear for the all-pass
    for (const made of context.biquads) expect(made.Q.value).toBeCloseTo(made.type === 'allpass' ? BUTTERWORTH_Q : BUTTERWORTH_Q_DB, 9);
    expect(BUTTERWORTH_Q_DB).toBeCloseTo(-3.0103, 4);
    expect([chain.low.gain.value, chain.mid.gain.value, chain.high.gain.value]).toEqual([1, 1, 1]);
    expect(chain.output).toBe(context.biquads[12]);
  });

  it('writes eq gains linearly and sweeps both filters of a pair, offset by base, reopening after', () => {
    const context = new MovesContext();
    const chain = makeMovesChain(asContext(context));
    applyMoves(chain, [
      { deck: 'a', kind: 'eq', band: 'low', at: 10, value: 1 },
      { deck: 'a', kind: 'eq', band: 'low', at: 11, value: 0 },
      { deck: 'a', kind: 'filter', filter: 'highpass', at: 10, hz: 30 },
      { deck: 'a', kind: 'filter', filter: 'highpass', at: 18, hz: 2000 },
    ], 5, 22050);
    expect((chain.low.gain as unknown as FakeAudioParam).events).toEqual([{ type: 'set', value: 1, at: 15 }, { type: 'ramp', value: 0, at: 16 }]);
    for (const made of [context.biquads[9], context.biquads[10]]) {
      expect(made.frequency.events).toEqual([
        { type: 'set', value: 30, at: 15 },
        { type: 'ramp', value: 2000, at: 23 },
        { type: 'set', value: 0, at: 23.05 },
      ]);
    }
    expect(context.biquads[11].frequency.events).toEqual([]);
  });

  it('builds the phase match as the chain\'s two all-passes', () => {
    const context = new MovesContext();
    const match = makePhaseMatch(asContext(context));
    expect(context.biquads.map((made) => [made.type, made.frequency.value])).toEqual([['allpass', LOW_SPLIT_HZ], ['allpass', HIGH_SPLIT_HZ]]);
    expect(match.input).toBe(context.biquads[0]);
    expect(match.output).toBe(context.biquads[1]);
  });
});

describe('the speed of the live brake (engine audit D12)', () => {
  it('ramps every source of A through the points of the brake, offset by base, within (0, 1]', () => {
    const sources = [{ playbackRate: new Param() }, { playbackRate: new Param() }];
    applyRate(sources as unknown as AudioBufferSourceNode[], [
      { deck: 'a', kind: 'rate', at: 11, value: 0.5 },
      { deck: 'a', kind: 'rate', at: 10, value: 1 },
      { deck: 'a', kind: 'rate', at: 12, value: 0.01 },
      { deck: 'a', kind: 'gain', at: 10, value: 1 },
    ], 2);
    for (const source of sources) {
      expect(source.playbackRate.events).toEqual([
        { type: 'set', value: 1, at: 12 },
        { type: 'ramp', value: 0.5, at: 13 },
        { type: 'ramp', value: MIN_RATE, at: 14 },
      ]);
    }
  });

  it('follows dsp.vinyl_brake: 1 - 0.92 u^2', () => {
    expect(brakeSpeed(0)).toBe(1);
    expect(brakeSpeed(0.5)).toBeCloseTo(0.77, 9);
    expect(brakeSpeed(1)).toBeCloseTo(0.08, 9);
    expect(brakeSpeed(2)).toBeCloseTo(0.08, 9);
  });
});

/** Engine audit D17: the live EQ against the render's zero-phase three-band split, measured. */
describe('the live EQ against the rendered EQ', () => {
  const rate = 44100;
  const hz = [20, 40, 60, 100, 150, 200, 300, 500, 1000, 1500, 2000, 2500, 3000, 5000, 8000, 12000, 16000, 20000];
  const db = (value: number) => 20 * Math.log10(Math.max(value, 1e-9));
  const worst = (gains: { low: number; mid: number; high: number }, from = 20, to = 20000) =>
    Math.max(...hz.filter((f) => f >= from && f <= to).map((f) => Math.abs(db(liveBandMagnitude(gains, f, rate)) - db(renderBandMagnitude(gains, f, rate)))));

  it('a cascaded Butterworth pair has exactly the reference filtfilt magnitude', () => {
    for (const f of hz) {
      const pair = biquadMagnitude('lowpass', LOW_SPLIT_HZ, f, rate) ** 2;
      const sos = lowpassSection(LOW_SPLIT_HZ, rate);
      const w = (2 * Math.PI * f) / rate;
      const mag = (c: readonly number[]) => Math.hypot(c[0] + c[1] * Math.cos(w) + c[2] * Math.cos(2 * w), c[1] * Math.sin(w) + c[2] * Math.sin(2 * w));
      const reference = (mag([sos.b0, sos.b1, sos.b2]) / mag([1, sos.a1, sos.a2])) ** 2;
      expect(pair).toBeCloseTo(reference, 9);
    }
  });

  it('untouched, both are flat: the live chain is an all-pass', () => {
    expect(worst({ low: 1, mid: 1, high: 1 })).toBeLessThan(1e-9);
  });

  it('matches every whole-band move and every partial one to within 0.01 dB where the reference keeps sound', () => {
    // in phase across each split, so any gains add as the zero-phase bands do
    for (const gains of [
      { low: 0, mid: 1, high: 1 }, { low: 1, mid: 0, high: 1 }, { low: 1, mid: 1, high: 0 },
      { low: 0.5, mid: 1, high: 1 }, { low: 0.25, mid: 0.7, high: 1 }, { low: 1, mid: 0.5, high: 0.2 },
    ]) {
      const kept = hz.filter((f) => renderBandMagnitude(gains, f, rate) > 0.05);
      const live = kept.map((f) => db(liveBandMagnitude(gains, f, rate)));
      const rendered = kept.map((f) => db(renderBandMagnitude(gains, f, rate)));
      const gap = Math.max(...live.map((value, index) => Math.abs(value - rendered[index])));
      expect(gap, JSON.stringify(gains)).toBeLessThan(0.01);
    }
  });

  it('measures what is left: the high band alone also loses what sits under 200 Hz', () => {
    // the reference's high band is the input less its 2,500 Hz low-pass, so it keeps a trace of
    // the lows; the crossover's high band is what is above 200 Hz split again. Only a move that
    // keeps the highs and cuts both other bands hears it, deep under the kept band.
    const gains = { low: 0, mid: 0, high: 1 };
    expect(worst(gains, 2000)).toBeLessThan(0.01);
    const at100 = db(liveBandMagnitude(gains, 100, rate)) - db(renderBandMagnitude(gains, 100, rate));
    expect(renderBandMagnitude(gains, 100, rate)).toBeLessThan(0.002); // under -54 dB in the reference
    expect(at100).toBeLessThan(0);
  });

  it('a band set to 0 is removed live where the render removes it', () => {
    // the shelves this replaced stopped at -40 dB; the crossover removes the band itself
    for (const gains of [{ low: 0, mid: 1, high: 1 }, { low: 1, mid: 0, high: 1 }, { low: 1, mid: 1, high: 0 }]) {
      const removed = hz.filter((f) => renderBandMagnitude(gains, f, rate) < 0.05);
      expect(removed.length, JSON.stringify(gains)).toBeGreaterThan(0);
      for (const f of removed) expect(db(liveBandMagnitude(gains, f, rate)), `${JSON.stringify(gains)} at ${f} Hz`).toBeLessThan(-20);
    }
  });
});

function timing(bpm: number): TrackTiming {
  const period = 60 / bpm;
  return { beats: Array.from({ length: 400 }, (_, beat) => beat * period), tempo: { bpm, confidence: 0.9, ambiguous: false }, durationSeconds: 60 };
}

describe('the scheduler plays scripted moves', () => {
  it('routes each layer through the chain and applies both decks\' moves', async () => {
    const context = new MovesContext();
    const graph = buildGraph(asContext(context));
    const store = createEngineStore();
    const timers = manualTimers();
    const seam: SeamProvider = () => scriptSeam({
      a: timing(120), b: timing(120), move: 'filter_sweep', bars: 4, exitBar: 20,
      abilities: { beatmatch: { ok: true }, eqFilters: { ok: true }, stretch: { ok: false, reason: 'x' }, stems: { ok: false, reason: 'x' }, echo: { ok: false, reason: 'x' } },
    });
    const scheduler = createScheduler({
      graph, store, timers, seam,
      load: async (index): Promise<LoadedTrack> => (index < 2 ? { kind: 'buffer', buffer: bufferOfSeconds(60) as unknown as AudioBuffer } : { kind: 'missing' }),
      hold: async () => { await context.suspend(); },
      wake: async () => { await context.resume(); return true; },
    });
    await scheduler.start(0, 0, true);
    context.advance(20); // the next song is now inside LOAD_NEXT_WITHIN
    timers.tick();
    await settle();
    expect(scheduler.lastTransition()).toMatchObject({ kind: 'seam_schedule', seamKind: 'beatmatch' });
    // two layers, thirteen biquads each; the first song's source feeds its chain, not its fader
    expect(context.biquads).toHaveLength(2 * CHAIN_BIQUADS);
    const firstInput = context.madeSources[0].connections[0] as FakeNode;
    expect(firstInput.connections).toEqual([context.biquads[0], context.biquads[3]]);
    const aHighpass = context.biquads[9];
    const bLowpass = context.biquads[CHAIN_BIQUADS + 11];
    const base = 0.05; // the first song started at the start lead
    expect(aHighpass.frequency.events[0]).toEqual({ type: 'set', value: 30, at: expect.closeTo(base + 40, 6) });
    expect(aHighpass.frequency.events[1]).toEqual({ type: 'ramp', value: 2000, at: expect.closeTo(base + 48, 6) });
    expect(bLowpass.frequency.events[0]).toMatchObject({ type: 'set', value: 300 });
    expect(context.madeSources[1].started[0].when).toBeCloseTo(base + 40, 6);
  });
});
