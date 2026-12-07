import { describe, expect, it, vi } from 'vitest';
import type { RenderSeamResponse, RenderSeamSource } from '../workers/renderWorker';
import type { NamedWindow, Voice } from '../stems/named';
import { longestStretch, makeSeam, type MakerInput, type MakerStems, type RankedOption, spansFor } from './seamMaker';
import { scriptFromJson } from './scriptJson';
import { failed, option, PASSED, RATE, ready, scriptText, song } from '../../test/renderScripts';

// The seam maker follows the Desktop's loop (choose_transition, tighten_beats, _best_move) over
// scripted audit outcomes. The render worker is a double that answers in order.

type Call = { script: Record<string, any>; sources: RenderSeamSource[]; timeoutMs: number };

function rig(answers: ((script: string) => RenderSeamResponse)[], input: Partial<MakerInput> & { options: RankedOption[] }) {
  const calls: Call[] = [];
  const render = vi.fn(async (script: string, sources: RenderSeamSource[], options: { timeoutMs: number }) => {
    calls.push({ script: JSON.parse(script), sources, timeoutMs: options.timeoutMs });
    const answer = answers.shift();
    if (!answer) throw new Error('rendered more often than the test expected');
    return answer(script);
  });
  const made: MakerInput = {
    fallback: { option: option('cut_on_one', 0, 30), script: scriptText({ aStart: 50 }) },
    a: song(1), b: song(2), render, fetchScript: vi.fn(async () => null), deadline: Date.now() + 60_000,
    ...input,
  };
  return { calls, render, input: made };
}

const ranked = (index: number, move: string, bars: number, exitBar: number, script?: string | null): RankedOption => ({ index, option: option(move, bars, exitBar), script });

describe('the seam maker', () => {
  it('plays the first option when its take passes, rendered once', async () => {
    const text = scriptText({ aStart: 10, bStart: 0, duration: 4 });
    const { calls, input } = rig([(script) => ready(script, PASSED)], { options: [ranked(0, 'bass_swap_blend', 16, 40, text)] });
    const made = await makeSeam(input);
    expect(made).toMatchObject({ status: 'clip', option: 0, move: 'bass_swap_blend', passed: true, fellBack: false, nearMiss: false });
    expect(calls).toHaveLength(1);
    if (made.status !== 'clip') return;
    // in_context's joins: A's sample at a_source_start, B's after b_source_end
    expect(made.rendered.aStartSample).toBe(10 * RATE);
    expect(made.rendered.bEndSample).toBe(4 * RATE);
    expect(made.rendered.switchAt).toBe(2);
    expect(made.attempts).toEqual([expect.objectContaining({ option: 0, facts: PASSED })]);
  });

  it('moves on as the repair rule says when a take fails: a shorter blend after "shorten"', async () => {
    const options = [
      ranked(0, 'bass_swap_blend', 16, 40, scriptText({ aStart: 10 })),
      ranked(1, 'filter_sweep', 16, 40, scriptText({ aStart: 20 })),
      ranked(2, 'bass_swap_blend', 8, 40, scriptText({ aStart: 30 })),
    ];
    const { calls, input } = rig([
      (script) => ready(script, failed('vocal overlap', 6, 2, 'shorten')),
      (script) => ready(script, PASSED),
    ], { options });
    const made = await makeSeam(input);
    expect(made).toMatchObject({ status: 'clip', option: 2 });
    expect(calls.map((call) => call.script.a.warp.source[0])).toEqual([10, 30]);
  });

  it('fetches a script the first answer did not carry, by the option\'s own index', async () => {
    const fetchScript = vi.fn(async (index: number) => scriptText({ aStart: index }));
    const { calls, input } = rig([(script) => ready(script, PASSED)], { options: [ranked(11, 'bass_swap_blend', 16, 40)], fetchScript });
    const made = await makeSeam(input);
    expect(fetchScript).toHaveBeenCalledWith(11);
    expect(made).toMatchObject({ status: 'clip', option: 0 });
    expect(calls[0].script.a.warp.source[0]).toBe(11);
  });

  it('steps over what this device cannot render, never rendering it and never counting it', async () => {
    const options = [
      ranked(0, 'bass_swap_blend', 16, 40, scriptText({ stem: true })),
      ranked(1, 'delay_throw', 0, 40, scriptText()),
      ranked(2, 'filter_sweep', 8, 41, scriptText({ bRate: 1.05, duration: 70 })),
      ranked(3, 'echo_out', 0, 42, null),
      ranked(4, 'reverb_wash', 0, 43, scriptText({ aStart: 12 })),
    ];
    const { calls, input } = rig([(script) => ready(script, PASSED)], { options, a: song(1, 120), b: song(2, 120) });
    const made = await makeSeam(input);
    expect(calls).toHaveLength(1);
    expect(made).toMatchObject({ status: 'clip', option: 4 });
    if (made.status !== 'clip') return;
    expect(made.attempts.slice(0, 4).map((attempt) => attempt.skipped)).toEqual([
      'it needs a stem this device does not have',
      'it needs the timing of sung words',
      'it changes the speed of more than a minute of a song',
      'the planner built no transition there',
    ]);
    expect(made.attempts.slice(0, 4).every((attempt) => attempt.facts === null)).toBe(true);
  });

  it('renders a stretch of over a minute of a song when the render is asked for Signalsmith Stretch (T-20261126-afe7)', async () => {
    const long = scriptText({ aStart: 12, bRate: 1.05, duration: 70 });
    expect(longestStretch(scriptFromJson(long))).toBeCloseTo(74.5, 6);
    expect(longestStretch(scriptFromJson(scriptText({ aStart: 12 })))).toBe(0);
    // WSOLA, by default: stepped over before anything is sent, and the fallback cut is made
    const wsola = rig([(script) => ready(script, PASSED)], { options: [ranked(0, 'bass_swap_blend', 32, 41, long)], a: song(1, 120), b: song(2, 120) });
    const refused = await makeSeam(wsola.input);
    expect(refused).toMatchObject({ status: 'clip', fellBack: true });
    if (refused.status === 'clip') expect(refused.attempts[0].skipped).toBe('it changes the speed of more than a minute of a song');
    // Signalsmith Stretch takes any length: the blend itself is rendered
    const signalsmith = rig([(script) => ready(script, PASSED)], { options: [ranked(0, 'bass_swap_blend', 32, 41, long)], a: song(1, 120), b: song(2, 120), stretch: 'signalsmith' });
    expect(await makeSeam(signalsmith.input)).toMatchObject({ status: 'clip', option: 0, fellBack: false });
    expect(signalsmith.calls[0].script.b.warp.source[1]).toBeCloseTo(73.5, 6);
  });

  it('leaves a key move to the renderer, stepping over the script when the renderer does not play one', async () => {
    const moved = JSON.parse(scriptText({ aStart: 10 }));
    moved.b.key_move = { semitones: -5, back: 3, fade: 0.04 };
    const options = [ranked(0, 'bass_swap_blend', 16, 40, JSON.stringify(moved)), ranked(1, 'echo_out', 0, 42, scriptText({ aStart: 12 }))];
    const refused = (): RenderSeamResponse => ({ id: 1, status: 'unsupported_here', implementation: 'web-render-1', reason: 'it needs a song moved to another key' });
    const { calls, input } = rig([refused, (script) => ready(script, PASSED)], { options });
    const made = await makeSeam(input);
    expect(calls).toHaveLength(2);
    expect(calls[0].script.b.key_move).toBeTruthy();
    expect(made).toMatchObject({ status: 'clip', option: 1 });
    if (made.status !== 'clip') return;
    expect(made.attempts[0]).toMatchObject({ option: 0, facts: null, skipped: 'it could not be made here: it needs a song moved to another key' });
  });

  it('renders each take at the level each song plays at here, from windows of those songs only', async () => {
    const { calls, input } = rig([(script) => ready(script, PASSED, { value: 0.05 })], {
      options: [ranked(0, 'bass_swap_blend', 16, 40, scriptText({ aStart: 10 }))],
      a: song(1, 60, 0.1, 0.5), b: song(2, 60, 0.1, 0.5),
    });
    const made = await makeSeam(input);
    expect(made.status).toBe('clip');
    expect(calls[0].script.a.facts.gain_db).toBeCloseTo(20 * Math.log10(0.5), 12);
    expect(calls[0].script.b.facts.gain_db).toBeCloseTo(20 * Math.log10(0.5), 12);
    expect(calls[0].sources.map((source) => [source.offset, source.channels[0].length])).toEqual([[10 * RATE, 4 * RATE], [0, 4 * RATE]]);
  });

  it('tightens the beats once when they missed by a steady gap, keeping the closer take', async () => {
    const text = scriptText({ aStart: 10, bStart: 5, beats: true, style: 'bass_swap_blend' });
    const { calls, input } = rig([
      (script) => ready(script, failed('beat alignment', 40, 20, 'change_recipe'), { beatOffset: 0.012 }),
      (script) => ready(script, PASSED),
    ], { options: [ranked(0, 'bass_swap_blend', 16, 40, text)] });
    const made = await makeSeam(input);
    expect(calls).toHaveLength(2);
    // tighten_beats: B's warp read `offset` earlier, so B plays that much later
    expect(calls[1].script.b.warp.source[0]).toBeCloseTo(5 - 0.012, 12);
    expect(made).toMatchObject({ status: 'clip', passed: true });
    if (made.status === 'clip') expect(made.attempts[0].tightened).toBe(true);
  });

  it('ends on the fallback cut, itself rendered and checked, when every option fails', async () => {
    const options = [ranked(0, 'bass_swap_blend', 16, 40, scriptText({ aStart: 10 })), ranked(1, 'filter_sweep', 8, 41, scriptText({ aStart: 20 }))];
    const { calls, input } = rig([
      (script) => ready(script, failed('low end clash', 0.9, 0.15, 'change_recipe')),
      (script) => ready(script, failed('low end clash', 0.9, 0.15, 'change_recipe')),
      (script) => ready(script, PASSED),
    ], { options });
    const made = await makeSeam(input);
    expect(calls.map((call) => call.script.a.warp.source[0])).toEqual([10, 20, 50]);
    expect(made).toMatchObject({ status: 'clip', option: 'fallback', fellBack: true, passed: true });
  });

  it('plays a near miss only when the fallback also fails, as planner_core/repair.py does (engine audit D3)', async () => {
    const near = failed('level fall', 4.5, 3.5, 'move_cue');
    const options = [ranked(0, 'bass_swap_blend', 16, 40, scriptText({ aStart: 10 }))];
    const cutFails = rig([(script) => ready(script, near), (script) => ready(script, failed('quiet time', 4, 1.2, 'close_gap'))], { options });
    expect(await makeSeam(cutFails.input)).toMatchObject({ status: 'clip', option: 0, nearMiss: true, fellBack: false });
    // a cut that passes wins over a near miss, as the repair rule says
    const cutClean = rig([(script) => ready(script, near), (script) => ready(script, PASSED)], { options });
    expect(await makeSeam(cutClean.input)).toMatchObject({ status: 'clip', option: 'fallback', move: 'cut_on_one', passed: true, fellBack: true });
    // a miss past the rule's slack is never held: the failing cut plays, as before
    const far = failed('level fall', 7, 3.5, 'move_cue');
    const tooFar = rig([(script) => ready(script, far), (script) => ready(script, failed('quiet time', 4, 1.2, 'close_gap'))], { options });
    expect(await makeSeam(tooFar.input)).toMatchObject({ status: 'clip', option: 'fallback', move: 'cut_on_one', passed: false, nearMiss: false });
    const echoClean = rig([(script) => ready(script, near), (script) => ready(script, PASSED)], {
      options,
      fallback: { option: option('echo_out', 0, 30), script: scriptText({ aStart: 50, style: 'echo_out' }) },
    });
    expect(await makeSeam(echoClean.input)).toMatchObject({ status: 'clip', option: 'fallback', move: 'echo_out', passed: true });
  });

  it('has no clip once the deadline has passed, and renders nothing', async () => {
    const { render, input } = rig([], { options: [ranked(0, 'bass_swap_blend', 16, 40, scriptText())], deadline: Date.now() - 1 });
    const made = await makeSeam(input);
    expect(made).toMatchObject({ status: 'none', reason: 'it ran out of time' });
    expect(render).not.toHaveBeenCalled();
  });

  it('gives each render only the time left before the deadline', async () => {
    let clock = 1_000;
    const { calls, input } = rig([(script) => ready(script, PASSED)], { options: [ranked(0, 'bass_swap_blend', 16, 40, scriptText())], now: () => clock, deadline: 31_000 });
    await makeSeam(input);
    expect(calls[0].timeoutMs).toBe(30_000);
    clock += 1;
  });

  it('refuses a clip of the wrong length, and one much louder than the songs around it', async () => {
    const options = [ranked(0, 'bass_swap_blend', 16, 40, scriptText())];
    const short = rig([(script) => ready(script, PASSED, { length: 100 })], { options });
    expect(await makeSeam(short.input)).toMatchObject({ status: 'none', reason: 'the transition came back the wrong length' });
    const loud = rig([(script) => ready(script, PASSED, { value: 0.5 })], { options });
    expect(await makeSeam(loud.input)).toMatchObject({ status: 'none', reason: 'it came out louder than the songs around it' });
  });

  it('resamples matching 48 kHz songs cleanly and returns a 48 kHz clip, while refusing mismatched song rates', async () => {
    const { render, input } = rig([(script) => ready(script, PASSED)], {
      options: [ranked(0, 'bass_swap_blend', 16, 40, scriptText({ aStart: 10 }))],
      a: song(1, 60, 0.1, 1, 48_000),
      b: song(2, 60, 0.1, 1, 48_000),
    });
    const made = await makeSeam(input);
    expect(render).toHaveBeenCalledTimes(1);
    expect(made).toMatchObject({ status: 'clip', passed: true });
    if (made.status === 'clip') {
      expect(made.rendered.sampleRate).toBe(48_000);
      expect(made.rendered.aStartSample).toBe(10 * 48_000);
      expect(made.rendered.bEndSample).toBe(4 * 48_000);
    }
    const mismatch = rig([], {
      options: [ranked(0, 'bass_swap_blend', 16, 40, scriptText())],
      a: song(1, 60, 0.1, 1, 44_100),
      b: song(2, 60, 0.1, 1, 48_000),
    });
    expect(await makeSeam(mismatch.input)).toMatchObject({ status: 'none' });
    expect(mismatch.render).not.toHaveBeenCalled();
  });
});

// A mashup's voice and vocals out: the script names stem windows, which the device splits first.
// A's voice comes from window 8 s to 14 s of song 1; B's band from 0 s to 6 s of song 2.
function stemScript(): string {
  const shape = JSON.parse(scriptText({ aStart: 10, duration: 4, style: 'mashup' }));
  shape.a.source = { song: 1, role: 'stem', stem: 'vocals', window: { start: 8, duration: 6 } };
  shape.a.window_origin = 8;
  const band = JSON.parse(JSON.stringify(shape.b));
  band.source = { song: 2, role: 'stem', stem: 'band', window: { start: 0, duration: 6 } };
  band.window_origin = 0;
  band.follows_b = true;
  shape.extras = [band];
  return JSON.stringify(shape);
}

/** Splits every window as a steady voice at `value`, or says it can't. */
function voices(value = 0.04, why: string | null = null) {
  const asked: NamedWindow[] = [];
  const stems: MakerStems = {
    cannotSplit: () => why,
    voice: async (window) => {
      asked.push(window);
      if (value < 0) return null;
      const length = Math.round(((window.endMs - window.startMs) / 1000) * RATE);
      const voice: Voice = { startMs: window.startMs, endMs: window.endMs, sampleRate: RATE, channels: [new Float32Array(length).fill(value), new Float32Array(length).fill(value)] };
      return voice;
    },
  };
  return { stems, asked };
}

describe('the seam maker with named stems', () => {
  it('splits the windows a script names, serves the voice and the band under it, and hears who sings from them', async () => {
    const heard: { spans?: unknown }[] = [];
    const { stems, asked } = voices(0.04);
    const { calls, input } = rig([(script) => ready(script, PASSED)], { options: [ranked(0, 'mashup', 16, 40, stemScript())], stems });
    const render = input.render;
    input.render = async (script, sources, options) => {
      heard.push({ spans: options.vocalSpans });
      return render(script, sources, options);
    };
    const made = await makeSeam(input);
    expect(made).toMatchObject({ status: 'clip', option: 0, move: 'mashup' });
    expect(asked).toEqual([{ songId: 1, startMs: 8000, endMs: 14000 }, { songId: 2, startMs: 0, endMs: 6000 }]);
    const [voice, mix, band] = calls[0].sources;
    expect(voice.ref).toEqual({ song: 1, role: 'stem', stem: 'vocals', window: { start: 8, duration: 6 } });
    // A reads its voice from 10 s, two seconds into the window
    expect(voice.offset).toBe(2 * RATE);
    expect(voice.length).toBe(6 * RATE);
    expect(voice.channels[0][0]).toBeCloseTo(0.04, 6);
    expect(mix.ref).toEqual({ song: 2, role: 'mix' });
    // the band is B's own window less the voice split from it: 0.1 - 0.04
    expect(band.ref).toEqual({ song: 2, role: 'stem', stem: 'band', window: { start: 0, duration: 6 } });
    expect(band.channels[0][10]).toBeCloseTo(0.06, 6);
    const spans = heard[0].spans as { a: [number, number][]; b: [number, number][] };
    expect(spans.a[0][0]).toBeCloseTo(8, 1);
    expect(spans.b[0][0]).toBeCloseTo(0, 1);
  });

  it('steps over a script whose stems cannot be split here, or were not split', async () => {
    const options = [ranked(0, 'mashup', 16, 40, stemScript()), ranked(1, 'echo_out', 0, 42, scriptText({ aStart: 12 }))];
    const none = rig([(script) => ready(script, PASSED)], { options });
    expect(await makeSeam(none.input)).toMatchObject({ status: 'clip', option: 1, attempts: [expect.objectContaining({ skipped: 'it needs a stem this device does not have' }), expect.anything()] });
    const gated = rig([(script) => ready(script, PASSED)], { options, stems: voices(0.04, 'The stem splitter isn’t measured on this device.').stems });
    expect(await makeSeam(gated.input)).toMatchObject({ status: 'clip', option: 1, attempts: [expect.objectContaining({ skipped: 'it needs stems, and the stem splitter isn’t measured on this device' }), expect.anything()] });
    const failed = rig([(script) => ready(script, PASSED)], { options, stems: voices(-1).stems });
    expect(await makeSeam(failed.input)).toMatchObject({ status: 'clip', option: 1, attempts: [expect.objectContaining({ skipped: 'its stems could not be split here' }), expect.anything()] });
    expect(failed.calls).toHaveLength(1);
  });

  it('hears who sings from the stems split ahead only where they cover what the overlap plays', () => {
    const script = scriptFromJson(scriptText({ aStart: 10, bStart: 0, duration: 4 }));
    const ahead = { a: { from: 8, to: 20, spans: [[11, 13]] as [number, number][] }, b: { from: 3, to: 9, spans: [[4, 5]] as [number, number][] } };
    expect(spansFor(script, undefined, ahead)).toEqual({ a: [[11, 13]] });
    expect(spansFor(script, undefined, ahead, { b: [[1, 2]] })).toEqual({ a: [[11, 13]], b: [[1, 2]] });
    expect(spansFor(script)).toEqual({});
  });
});

