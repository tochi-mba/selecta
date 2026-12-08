import { describe, expect, it } from 'vitest';
import { neededShifter, type RenderSeamRequest, renderSeam } from '../workers/renderWorker';
import { BACKSPIN_MOST_DRAG, backspin, reverseSwell, roomResponse, spinPath, vinylBrake } from './effects';
import { renderScript, type SourceProvider, type StageName } from './engine';
import type { Channels } from './filters';
import type { PitchShifter } from './pitchShift';
import { SAMPLE_RATE } from './script';
import { scriptFromDict } from './scriptJson';
import { scriptText } from '../../test/renderScripts';
import { wsolaStretcher } from './warpStretch';

// The browser's spins and key moves (scriptFx.ts, effects.ts, pitchShift.ts, engine.ts hooks).
// Sample-exact parity with Python is the device-render goldens' job (tools/golden_cases/spins.py);
// these check the shape of each move on hand-made audio.

/** A stand-in shifter that turns the signal upside down: exact, so the hooks can be checked
 * sample for sample. */
const flip: PitchShifter = { id: 'flip', shift: (channels) => channels.map((channel) => Float32Array.from(channel, (value) => -value)) };

/** Thirty seconds of a different chord per song. */
const provider: SourceProvider = {
  samples(ref) {
    const hz = 110 * (1 + Number(ref.song));
    const channel = Float32Array.from({ length: 30 * SAMPLE_RATE }, (_, index) => 0.3 * Math.sin((2 * Math.PI * hz * index) / SAMPLE_RATE) + 0.1 * Math.sin((2 * Math.PI * 1.5 * hz * index) / SAMPLE_RATE));
    return { channels: [channel, channel.slice()], sampleRate: SAMPLE_RATE };
  },
};

const never: SourceProvider = { samples: () => { throw new Error('read audio'); } };

function keyMovedScript(side: 'a' | 'b', stem = false) {
  const data = JSON.parse(scriptText({ stem })) as Record<string, Record<string, unknown>>;
  data[side].key_move = { semitones: 3, back: 3, fade: 0.04 };
  return { moved: scriptFromDict(data), plain: scriptFromDict(JSON.parse(scriptText({ stem }))) };
}

function stages(script: ReturnType<typeof scriptFromDict>, pitch?: PitchShifter) {
  const found: Partial<Record<StageName, Channels>> = {};
  const result = renderScript(script, provider, wsolaStretcher, { pitch, onStage: (name, audio) => (found[name] = audio) });
  return { result, found };
}

const at = (seconds: number) => Math.round(seconds * SAMPLE_RATE);

function rms(channel: Float32Array, from: number, to: number): number {
  let sum = 0;
  for (let index = from; index < to; index += 1) sum += channel[index] * channel[index];
  return Math.sqrt(sum / Math.max(1, to - from));
}

describe('a key move in the browser', () => {
  it('is refused without a shifter, before any audio is read', () => {
    const { moved } = keyMovedScript('b');
    expect(renderScript(moved, never, wsolaStretcher)).toMatchObject({ status: 'unsupported_here', reason: 'a song moved to another key' });
  });

  for (const [side, stem, stage] of [['b', false, 'placed_b'], ['a', true, 'placed_a']] as const) {
    it(`moves ${side === 'b' ? 'B' : "A's stem"} until the step back, then plays it unmoved sample for sample`, () => {
      const { moved, plain } = keyMovedScript(side, stem);
      const shifted = stages(moved, flip);
      const unmoved = stages(plain);
      expect(shifted.result.status).toBe('ready');
      if (shifted.result.status !== 'ready') return;
      expect(shifted.result.implementation.endsWith('+wsola-stretch-v1+flip')).toBe(true);
      const mine = shifted.found[stage]!;
      const theirs = unmoved.found[stage]!;
      const fadeFrom = at(3 - 0.04);
      const back = at(3);
      for (const [c, channel] of mine.entries()) {
        let before = 0;
        let after = 0;
        for (let index = 0; index < fadeFrom; index += 1) before = Math.max(before, Math.abs(channel[index] + theirs[c][index]));
        for (let index = back; index < channel.length; index += 1) after = Math.max(after, Math.abs(channel[index] - theirs[c][index]));
        expect(before).toBe(0);
        expect(after).toBe(0);
        expect(rms(theirs[c], 0, fadeFrom)).toBeGreaterThan(0.1);
      }
    });
  }

  it('is moved in the render worker with the shifter it loads only for a key move', async () => {
    let loads = 0;
    const load = async () => {
      loads += 1;
      return flip;
    };
    const data = JSON.parse(scriptText()) as Record<string, Record<string, unknown>>;
    data.b.key_move = { semitones: 3, back: 3, fade: 0.04 };
    const plainRequest = { id: 1, task: 'renderSeam', script: scriptText(), sources: [], enabled: true } as RenderSeamRequest;
    const movedRequest = { ...plainRequest, script: JSON.stringify(data) };
    expect(await neededShifter(plainRequest, load)).toBeUndefined();
    expect(await neededShifter({ ...movedRequest, enabled: false }, load)).toBeUndefined();
    expect(loads).toBe(0);
    expect(await neededShifter(movedRequest, load)).toBe(flip);
    expect(loads).toBe(1);
    expect(await neededShifter({ ...plainRequest, script: '{not json' }, load)).toBeUndefined();
    expect(await neededShifter(movedRequest, async () => null)).toBeUndefined();
    // without one the worker refuses the key move rather than play it in the recorded key
    expect(renderSeam(movedRequest).response).toMatchObject({ status: 'unsupported_here', reason: 'a song moved to another key' });
  });
});

describe('a backspin', () => {
  // the record read backwards: ones after `step`, silence before it, so only a backwards read
  // goes quiet part way through the spin
  const step = 5;
  const audio: Channels = [0, 1].map(() => Float32Array.from({ length: at(8) }, (_, index) => (index >= at(step) ? 0.5 : 0)));
  const [start, end, back] = [6, 6.5, 2];
  const spun = backspin(audio, start, end, back);

  it('leaves A as it was before the spin and silent after it', () => {
    for (const [c, channel] of spun.entries()) {
      expect(channel.length).toBe(audio[c].length);
      let before = 0;
      for (let index = 0; index < at(start); index += 1) before = Math.max(before, Math.abs(channel[index] - audio[c][index]));
      expect(before).toBe(0);
      expect(channel.subarray(at(end)).every((value) => value === 0)).toBe(true);
      expect(channel.every(Number.isFinite)).toBe(true);
    }
  });

  it('reads backwards from where it starts', () => {
    const span = at(end) - at(start);
    const early = rms(spun[0], at(start) + Math.round(0.04 * span), at(start) + Math.round(0.12 * span));
    const late = rms(spun[0], at(start) + Math.round(0.4 * span), at(start) + Math.round(0.7 * span));
    // early on the spin is still over the ones just before `start`; past half its distance it
    // reads the silence before `step`
    expect(early).toBeGreaterThan(0.1);
    expect(late).toBeLessThan(0.02);
  });

  it('leaves a spin with nowhere to go alone', () => {
    expect(backspin(audio, 0, 0.5, 2)).toBe(audio);
    expect(backspin(audio, 6, 6.00005, 2)).toBe(audio);
  });
});

describe("a backspin's hand drag and a brake's stop (vary.backspin, vary.vinyl_brake)", () => {
  it('drags the record forwards to a stop before throwing it back, and plays as before without', () => {
    const [span, back] = [2000, 900];
    const plain = spinPath(span, back);
    const same = spinPath(span, back, 0);
    expect(Array.from(same.distance)).toEqual(Array.from(plain.distance));
    const { distance, speed } = spinPath(span, back, 0.3);
    const split = Math.floor(0.3 * span);
    for (let index = 1; index < split; index += 1) expect(distance[index]).toBeLessThan(distance[index - 1]);
    expect(speed[0]).toBe(1);
    expect(speed[split - 1]).toBeLessThan(0.01);
    expect(distance[span - 1]).toBeCloseTo(back - split / 2, 6);
    const capped = spinPath(span, back, 0.9);
    expect(capped.distance[span - 1]).toBeCloseTo(back - Math.floor(span * BACKSPIN_MOST_DRAG) / 2, 6);
    const audio: Channels = [0, 1].map(() => new Float32Array(at(8)).fill(0.5));
    const dragged = backspin(audio, 6, 6.8, 2, 0.3);
    expect(dragged[0].subarray(at(6.8)).every((value) => value === 0)).toBe(true);
    const stop = at(6) + Math.floor(0.3 * (at(6.8) - at(6)));
    expect(rms(dragged[0], stop - 350, stop)).toBeLessThan(0.5 * rms(dragged[0], at(6), at(6) + 1700));
  });

  it('stops a brake like a motor by default, or by hand, or as a slow motor', () => {
    const ramp = Float32Array.from({ length: at(4) }, (_, index) => index / SAMPLE_RATE);
    const audio: Channels = [ramp, ramp.slice()];
    const motor = vinylBrake(audio, 2, 3);
    expect(Array.from(vinylBrake(audio, 2, 3, 2, 0.08)[0])).toEqual(Array.from(motor[0]));
    const hand = vinylBrake(audio, 2, 3, 1, 0.04);
    const slow = vinylBrake(audio, 2, 3, 3, 0.08);
    const speed = (braked: Channels, share: number) => {
      const index = at(2) + Math.floor(share * (at(3) - at(2)));
      return ((braked[0][index + 1] - braked[0][index - 1]) * SAMPLE_RATE) / 2;
    };
    expect(speed(hand, 0.5)).toBeCloseTo(1 - 0.96 * 0.5, 1);
    expect(speed(hand, 0.999)).toBeCloseTo(0.04, 1);
    expect(speed(slow, 0.5)).toBeGreaterThan(speed(motor, 0.5));
    expect(speed(motor, 0.5)).toBeGreaterThan(speed(hand, 0.5));
  });
});

describe('a reverse swell', () => {
  const landing = 4;
  const beat = 0.5;
  const audio: Channels = [0, 1].map(() => Float32Array.from({ length: at(8) }, (_, index) => (index >= at(landing) ? 0.4 * Math.sin((2 * Math.PI * 220 * index) / SAMPLE_RATE) : 0)));
  const decay = 1.0;
  const swell = reverseSwell(audio, landing, beat, decay, 0.45, 0.5, 400);
  const room = roomResponse(decay, 0.45)[0].length;

  it('rises out of silence and ends exactly on the landing', () => {
    for (const channel of swell) {
      expect(channel.length).toBe(audio[0].length);
      expect(channel.subarray(0, at(landing) - room).every((value) => value === 0)).toBe(true);
      expect(channel.subarray(at(landing)).every((value) => value === 0)).toBe(true);
      expect(channel.every(Number.isFinite)).toBe(true);
      const first = rms(channel, at(landing) - room, at(landing) - room + Math.round(room / 10));
      const last = rms(channel, at(landing) - Math.round(room / 10), at(landing));
      expect(last).toBeGreaterThan(4 * first);
    }
  });

  it('tops out a little under the beat it was made from', () => {
    const top = rms(swell[0], at(landing) - at(beat / 2), at(landing));
    const hit = rms(audio[0], at(landing), at(landing + beat));
    expect(top / hit).toBeGreaterThan(0.3);
    expect(top / hit).toBeLessThan(0.7);
  });

  it('is silent when there is nothing to make it from', () => {
    const silent: Channels = [new Float32Array(at(8)), new Float32Array(at(8))];
    expect(reverseSwell(silent, landing, beat, decay, 0.45, 0.5, 400).every((channel) => channel.every((value) => value === 0))).toBe(true);
  });
});
