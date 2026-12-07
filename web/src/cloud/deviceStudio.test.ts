import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { failed, PASSED, ready, scriptText, song } from '../dsp/render/testScripts';
import { setFlags } from '../flags';
import type { NamedWindow, Voice } from '../dsp/stems/named';
import { DeviceStudio, type CandidatesAnswer, type StudioDeps, type StudioSong } from './deviceStudio';
import { RenderSpeedGate, SLOW_RENDER_REASON } from '../dsp/render/speedGate';
import { RETRY_BACKOFF_MS } from './studioRetry';

// Render-ahead in play order: the next seam first, then the one after, one at a time; work for a
// seam that no longer comes is dropped; a skip never waits.

const sha = (n: number) => n.toString(16).padStart(64, '0');
const at = (n: number): StudioSong => ({ songId: n, sha: sha(n) });
const FINGERPRINT = 'f'.repeat(64);

const answer = (a: number, b: number): CandidatesAnswer => ({
  max_repairs: 4, fingerprint: FINGERPRINT,
  options: [{ index: 0, option: { move: 'bass_swap_blend', bars: 16, exit_cue: [40, 80, 'phrase', 0.8, 0], entry_cue: [0, 0, 'phrase', 0.8, 0] }, script: JSON.parse(scriptText({ a, b })), has_script: true }],
  fallback: null,
});

type Render = { a: number; b: number; signal?: AbortSignal; release(): void };

function rig(order: number[]) {
  const renders: Render[] = [];
  const decoded = new Map(order.map((songId, index) => [index, song(songId).audio as unknown as AudioBuffer]));
  const deps: StudioDeps = {
    candidates: vi.fn(async (a: number, b: number) => answer(a, b)),
    script: vi.fn(async () => null),
    measured: vi.fn(async () => true),
    audio: vi.fn(async (index: number) => decoded.get(index) ?? null),
    level: async () => 1,
    render: (script, _sources, options) => new Promise((resolve, reject) => {
      const parsed = JSON.parse(script);
      renders.push({ a: parsed.a.source.song, b: parsed.b.source.song, signal: options.signal, release: () => resolve(ready(script, PASSED)) });
      options.signal?.addEventListener('abort', () => reject(new DOMException('The render was abandoned.', 'AbortError')));
    }),
    store: null,
  };
  return { studio: new DeviceStudio(deps), deps, renders, decoded };
}

const ON = { 'cloud.brain': true, 'cloud.device_analysis': true, 'cloud.device_render': true };

beforeEach(() => setFlags(ON));
afterEach(() => setFlags(null));

describe('rendering ahead in play order', () => {
  it('prepares the next seam first, then the one after, one at a time', async () => {
    const { studio, renders } = rig([1, 2, 3, 4]);
    studio.follow([at(1), at(2), at(3), at(4)], 0);
    await vi.waitFor(() => expect(renders).toHaveLength(1));
    expect(renders[0]).toMatchObject({ a: 1, b: 2 });
    // nothing else renders while that one does
    await new Promise((done) => setTimeout(done, 20));
    expect(renders).toHaveLength(1);
    renders[0].release();
    await vi.waitFor(() => expect(renders).toHaveLength(2));
    expect(renders[1]).toMatchObject({ a: 2, b: 3 });
    renders[1].release();
    // two ahead at most: the seam into the fourth song waits for the play head
    await new Promise((done) => setTimeout(done, 20));
    expect(renders).toHaveLength(2);
  });

  it('hands over a finished clip made from these songs at these levels', async () => {
    const { studio, renders, decoded } = rig([1, 2, 3]);
    studio.follow([at(1), at(2), at(3)], 0);
    await vi.waitFor(() => expect(renders).toHaveLength(1));
    renders[0].release();
    const ask = { a: at(1), b: at(2), from: decoded.get(0)!, to: decoded.get(1)!, levels: { a: 1, b: 1 } };
    await vi.waitFor(async () => expect(await studio.clipFor(ask, 0)).toMatchObject({ status: 'clip', move: 'bass_swap_blend' }));
  });

  it('drops the work for a seam the new order no longer has, abandoning its render', async () => {
    const { studio, renders } = rig([1, 2, 3, 4]);
    studio.follow([at(1), at(2), at(3), at(4)], 0);
    await vi.waitFor(() => expect(renders).toHaveLength(1));
    // song 2 removed: the seam 1 > 2 no longer comes
    studio.follow([at(1), at(3), at(4)], 0);
    expect(renders[0].signal?.aborted).toBe(true);
    await vi.waitFor(() => expect(renders).toHaveLength(2));
    expect(renders[1]).toMatchObject({ a: 1, b: 3 });
  });

  it('never makes a skip wait: a seam with nothing prepared answers at once', async () => {
    const { studio, decoded } = rig([1, 2, 3, 4]);
    const ask = { a: at(3), b: at(4), from: decoded.get(2)!, to: decoded.get(3)!, levels: { a: 1, b: 1 } };
    const began = Date.now();
    expect(await studio.clipFor(ask, 0)).toBeNull();
    expect(Date.now() - began).toBeLessThan(50);
  });

  it('stops waiting when the wait runs out, while the render goes on', async () => {
    const { studio, renders, decoded } = rig([1, 2]);
    const ask = { a: at(1), b: at(2), from: decoded.get(0)!, to: decoded.get(1)!, levels: { a: 1, b: 1 } };
    expect(await studio.clipFor(ask, 30)).toBeNull();
    await vi.waitFor(() => expect(renders).toHaveLength(1));
    expect(renders[0].signal?.aborted).toBe(false);
  });

  it('makes a seam asked for now ahead of one further on, with the songs it was handed', async () => {
    const { studio, renders, decoded } = rig([1, 2, 3, 4]);
    studio.follow([at(1), at(2), at(3), at(4)], 1);
    await vi.waitFor(() => expect(renders).toHaveLength(1));
    expect(renders[0]).toMatchObject({ a: 2, b: 3 });
    const ask = { a: at(1), b: at(2), from: decoded.get(0)!, to: decoded.get(1)!, levels: { a: 1, b: 1 } };
    const asked = studio.clipFor(ask, 5_000);
    expect(renders[0].signal?.aborted).toBe(true);
    await vi.waitFor(() => expect(renders).toHaveLength(2));
    expect(renders[1]).toMatchObject({ a: 1, b: 2 });
    renders[1].release();
    expect(await asked).toMatchObject({ status: 'clip' });
  });

  it('does nothing with the flag off or not named by the server: playback stays as it is', async () => {
    setFlags({ 'cloud.brain': true, 'cloud.device_analysis': true });
    const { studio, renders, deps, decoded } = rig([1, 2, 3]);
    studio.follow([at(1), at(2), at(3)], 0);
    await new Promise((done) => setTimeout(done, 20));
    expect(renders).toHaveLength(0);
    expect(deps.candidates).not.toHaveBeenCalled();
    expect(await studio.clipFor({ a: at(1), b: at(2), from: decoded.get(0)!, to: decoded.get(1)!, levels: { a: 1, b: 1 } }, 1000)).toBeNull();
    setFlags({ ...ON, 'cloud.device_render': false });
    studio.follow([at(1), at(2), at(3)], 0);
    await new Promise((done) => setTimeout(done, 20));
    expect(renders).toHaveLength(0);
  });

  it('skips a pair that is not measured here and in the account, without rendering', async () => {
    const { studio, renders, deps, decoded } = rig([1, 2]);
    vi.mocked(deps.measured).mockResolvedValue(false);
    const outcome = await studio.clipFor({ a: at(1), b: at(2), from: decoded.get(0)!, to: decoded.get(1)!, levels: { a: 1, b: 1 } }, 1000);
    expect(outcome).toMatchObject({ status: 'none' });
    expect(renders).toHaveLength(0);
  });
});

describe('a waiting request\'s transitions (T-20261126-a246)', () => {
  it('makes them after the play order\'s own, from the songs decoded by id, and tells what it is doing', async () => {
    const { studio, renders, deps, decoded } = rig([1, 2, 3]);
    decoded.set(9, song(9).audio as unknown as AudioBuffer);
    deps.songAudio = vi.fn(async (one: StudioSong) => decoded.get(one.songId) ?? null);
    const seen: unknown[] = [];
    studio.state.subscribe(() => seen.push(studio.state.get()));
    studio.prepareFor([{ a: at(1), b: at(9) }, { a: at(9), b: at(2) }]);
    studio.follow([at(1), at(2), at(3)], 0);
    await vi.waitFor(() => expect(renders).toHaveLength(1));
    // the mix's own next transition comes first
    expect(renders[0]).toMatchObject({ a: 1, b: 2 });
    expect(studio.state.get()).toMatchObject({ making: { a: 1, b: 2, forRequest: false }, waiting: 3 });
    renders[0].release();
    await vi.waitFor(() => expect(renders).toHaveLength(2));
    renders[1].release();
    await vi.waitFor(() => expect(renders).toHaveLength(3));
    expect(renders[2]).toMatchObject({ a: 1, b: 9 });
    expect(studio.state.get()).toMatchObject({ making: { a: 1, b: 9, forRequest: true } });
    renders[2].release();
    await vi.waitFor(() => expect(renders).toHaveLength(4));
    expect(renders[3]).toMatchObject({ a: 9, b: 2 });
    renders[3].release();
    await vi.waitFor(() => expect(studio.state.get()).toMatchObject({ making: null, waiting: 0, made: 4 }));
    expect(studio.holds(at(9), at(2))).toBe(true);
    expect(deps.songAudio).toHaveBeenCalled();
    expect(seen.length).toBeGreaterThan(3);
  });

  it('drops a request\'s transitions once no placement needs them', async () => {
    const { studio, renders, deps, decoded } = rig([1, 2]);
    decoded.set(9, song(9).audio as unknown as AudioBuffer);
    deps.songAudio = vi.fn(async (one: StudioSong) => decoded.get(one.songId) ?? null);
    studio.prepareFor([{ a: at(1), b: at(9) }]);
    await vi.waitFor(() => expect(renders).toHaveLength(1));
    studio.prepareFor([]);
    expect(renders[0].signal?.aborted).toBe(true);
    expect(studio.state.get()).toMatchObject({ waiting: 0 });
  });

  it('asks for nothing without a way to read a song by id, or with the flag off', async () => {
    const { studio, renders } = rig([1, 2]);
    studio.prepareFor([{ a: at(1), b: at(9) }]);
    await new Promise((done) => setTimeout(done, 20));
    expect(renders).toHaveLength(0);
  });
});

describe('stems split on this device (the mashup and vocals out)', () => {
  it('splits the best-ranked option’s named windows as the planner answers, and hears who sings', async () => {
    const named = JSON.parse(scriptText({ a: 1, b: 2, aStart: 10 }));
    named.a.source = { song: 1, role: 'stem', stem: 'vocals', window: { start: 8, duration: 6 } };
    named.a.window_origin = 8;
    const { studio, deps, renders } = rig([1, 2]);
    deps.candidates = vi.fn(async () => ({ ...answer(1, 2), options: [{ ...answer(1, 2).options![0], option: { ...answer(1, 2).options![0].option, move: 'mashup' }, script: named }] }));
    const asked: { song: number; window: NamedWindow; audio: unknown }[] = [];
    const voice = (window: NamedWindow): Voice => {
      const length = Math.round(((window.endMs - window.startMs) / 1000) * 44_100);
      return { startMs: window.startMs, endMs: window.endMs, sampleRate: 44_100, channels: [new Float32Array(length).fill(0.1), new Float32Array(length).fill(0.1)] };
    };
    deps.stems = {
      cannotSplit: () => null,
      voice: vi.fn(async (song, audio, window) => {
        asked.push({ song: song.songId, window, audio });
        return voice(window);
      }),
      heard: vi.fn(async (_song, part) => (part === 'head' ? { from: 0, to: 45, spans: [[1, 2]] as [number, number][] } : null)),
      clear: vi.fn(),
    };
    const spans: unknown[] = [];
    const render = deps.render;
    deps.render = (script, sources, options) => {
      spans.push(options.vocalSpans);
      return render(script, sources, options);
    };
    studio.follow([at(1), at(2)], 0);
    await vi.waitFor(() => expect(renders).toHaveLength(1));
    // split ahead when the answer came, then asked for again by the take: one window, A's decode
    expect(asked.map((one) => [one.song, one.window])).toEqual([[1, { songId: 1, startMs: 8000, endMs: 14000 }], [1, { songId: 1, startMs: 8000, endMs: 14000 }]]);
    expect(asked[0].audio).toBe(await deps.audio(0));
    expect(deps.stems.heard).toHaveBeenCalledWith(at(1), 'tail');
    expect(deps.stems.heard).toHaveBeenCalledWith(at(2), 'head');
    const heard = spans[0] as { a: [number, number][]; b: [number, number][] };
    expect(heard.a[0][0]).toBeCloseTo(8, 1);
    expect(heard.b).toEqual([[1, 2]]);
    renders[0].release();
    studio.dispose();
    expect(deps.stems.clear).toHaveBeenCalled();
  });
});


describe('the device fixes in the studio (engine audit D2, D9, D10, D16, C1)', () => {
  const pair = (decoded: Map<number, AudioBuffer>) => ({ a: at(1), b: at(2), from: decoded.get(0)!, to: decoded.get(1)!, levels: { a: 1, b: 1 } });

  it('answers a failed seam with its failure until its backoff has passed, then tries again (D2)', async () => {
    let clock = 1_000;
    const { deps, decoded } = rig([1, 2]);
    const candidates = vi.fn(async () => null);
    const studio = new DeviceStudio({ ...deps, candidates, now: () => clock, speed: null });
    expect(await studio.clipFor(pair(decoded), 1_000)).toMatchObject({ status: 'none', reason: 'the planner had no transition for these songs' });
    expect(await studio.clipFor(pair(decoded), 1_000)).toMatchObject({ status: 'none' });
    expect(candidates).toHaveBeenCalledTimes(1);
    clock += RETRY_BACKOFF_MS[0];
    expect(await studio.clipFor(pair(decoded), 1_000)).toMatchObject({ status: 'none' });
    expect(candidates).toHaveBeenCalledTimes(2);
    studio.dispose();
  });

  it('keeps on the device only a clip that passed or was a near miss, under the stretcher that made it (D2, D16)', async () => {
    const put = vi.fn(async () => undefined);
    const store = { get: vi.fn(async () => null), put };
    const withCut = (a: number, b: number): CandidatesAnswer => ({
      ...answer(a, b),
      fallback: { index: -1, option: { move: 'cut_on_one', bars: 0, exit_cue: [48, 96, 'phrase', 0.8, 0], entry_cue: [0, 0, 'phrase', 0.8, 0] }, script: JSON.parse(scriptText({ a, b })), has_script: true },
    });
    const near = failed('level fall', 4.5, 3.5, 'move_cue');
    const bad = failed('quiet time', 4, 1.2, 'close_gap');
    for (const [facts, kept] of [[PASSED, true], [near, true], [bad, false]] as const) {
      put.mockClear();
      const { deps, decoded } = rig([1, 2]);
      const studio = new DeviceStudio({ ...deps, candidates: vi.fn(async (a: number, b: number) => withCut(a, b)), store, speed: null, render: (script) => Promise.resolve(ready(script, facts)) });
      expect(await studio.clipFor(pair(decoded), 5_000)).toMatchObject({ status: 'clip', passed: facts.passed });
      expect(put).toHaveBeenCalledTimes(kept ? 1 : 0);
      studio.dispose();
    }
    // with render.device_stretch named on, a clip made with WSOLA is not kept as Signalsmith's
    setFlags({ ...ON, 'render.device_stretch': true });
    put.mockClear();
    const { deps, decoded } = rig([1, 2]);
    const studio = new DeviceStudio({ ...deps, store, speed: null, render: (script) => Promise.resolve(ready(script, PASSED)) });
    expect(await studio.clipFor(pair(decoded), 5_000)).toMatchObject({ status: 'clip' });
    expect(store.get).toHaveBeenLastCalledWith(expect.objectContaining({ implementation: expect.stringContaining('signalsmith') }));
    expect(put).not.toHaveBeenCalled();
    studio.dispose();
  });

  it('renders a blend stretching over a minute of a song only when the worker is asked for Signalsmith Stretch (T-20261126-afe7)', async () => {
    const long = (a: number, b: number): CandidatesAnswer => ({
      max_repairs: 4, fingerprint: FINGERPRINT,
      options: [{ index: 0, option: { move: 'bass_swap_blend', bars: 32, exit_cue: [40, 80, 'phrase', 0.8, 0], entry_cue: [0, 0, 'phrase', 0.8, 0] }, script: JSON.parse(scriptText({ a, b, bRate: 1.05, duration: 70 })), has_script: true }],
      fallback: null,
    });
    const decoded = new Map([[0, song(1, 120).audio as unknown as AudioBuffer], [1, song(2, 120).audio as unknown as AudioBuffer]]);
    // WSOLA takes a minute of song at most, so the blend is stepped over; Signalsmith takes it
    for (const [named, renders] of [[ON, 0], [{ ...ON, 'render.device_stretch': true }, 1]] as const) {
      setFlags(named);
      const { deps } = rig([1, 2]);
      let rendered = 0;
      const render: StudioDeps['render'] = (script) => { rendered += 1; return Promise.resolve(ready(script, PASSED)); };
      const studio = new DeviceStudio({ ...deps, candidates: vi.fn(async (a: number, b: number) => long(a, b)), render, speed: null });
      expect(await studio.clipFor(pair(decoded), 5_000)).toMatchObject({ status: renders ? 'clip' : 'none' });
      expect(rendered).toBe(renders);
      studio.dispose();
    }
  });

  it('lets go of clip audio over the memory bound and makes the seam again when asked (D9)', async () => {
    const { deps, decoded } = rig([1, 2]);
    let renders = 0;
    const render: StudioDeps['render'] = (script) => { renders += 1; return Promise.resolve(ready(script, PASSED)); };
    const tight = new DeviceStudio({ ...deps, render, speed: null, memoryBytes: 1 });
    expect(await tight.clipFor(pair(decoded), 5_000)).toMatchObject({ status: 'clip' });
    // not the next seam of a play order: its audio goes at once
    expect(tight.holds(at(1), at(2))).toBe(false);
    expect(await tight.clipFor(pair(decoded), 5_000)).toMatchObject({ status: 'clip' });
    expect(renders).toBe(2);
    tight.dispose();
    const roomy = new DeviceStudio({ ...deps, render, speed: null, memoryBytes: 1 << 30 });
    expect(await roomy.clipFor(pair(decoded), 5_000)).toMatchObject({ status: 'clip' });
    expect(roomy.holds(at(1), at(2))).toBe(true);
    roomy.dispose();
  });

  it('makes no clips on a device measured too slow to have them in time (D10)', async () => {
    const items = new Map<string, string>();
    const store = { getItem: (key: string) => items.get(key) ?? null, setItem: (key: string, value: string) => void items.set(key, value), removeItem: (key: string) => void items.delete(key) };
    const speed = new RenderSpeedGate('test', store);
    for (let take = 0; take < 4; take += 1) speed.record(30, 30_000);
    const { deps, decoded, renders } = rig([1, 2, 3]);
    const studio = new DeviceStudio({ ...deps, speed });
    expect(await studio.clipFor(pair(decoded), 5_000)).toMatchObject({ status: 'none', reason: SLOW_RENDER_REASON });
    studio.follow([at(1), at(2), at(3)], 0);
    await new Promise((done) => setTimeout(done, 20));
    expect(renders).toHaveLength(0);
    expect(deps.candidates).not.toHaveBeenCalled();
    studio.dispose();
  });

  it('asks the planner again from the end of the seam before when its choice starts inside it (C1)', async () => {
    const plain = (exit: number): CandidatesAnswer => ({
      fingerprint: FINGERPRINT, options: [{ index: 0, option: { move: 'bass_swap_blend', bars: 16, exit_cue: [40, exit, 'phrase', 0.8, 0], entry_cue: [0, 0, 'phrase', 0.8, 0] } }],
    });
    const { deps } = rig([1, 2]);
    const candidates = vi.fn(async (_a: number, _b: number, _variety?: unknown, leaveAfter?: number) => plain(leaveAfter ?? 80));
    const studio = new DeviceStudio({ ...deps, candidates, speed: null });
    expect(await studio.candidates(1, 2, 90)).toEqual(plain(90));
    expect(candidates.mock.calls.map((call) => call[3])).toEqual([undefined, 90]);
    // a choice after the seam before is kept as answered
    candidates.mockClear();
    const other = new DeviceStudio({ ...deps, candidates, speed: null });
    expect(await other.candidates(1, 2, 60)).toEqual(plain(80));
    expect(candidates).toHaveBeenCalledTimes(1);
    studio.dispose();
    other.dispose();
  });
});

describe('the mix so far in the planner\'s asks (planner.mix_variety)', () => {
  /** Song n of the play order ends at (n + 1) * 100 s; each script lists the drop lift's kill-slam. */
  function mixRig(order: number[]) {
    const made = rig(order);
    made.deps.mixSecond = (index: number) => (index + 1) * 100 + 0.5;
    made.deps.candidates = vi.fn(async (a: number, b: number) => {
      const plain = answer(a, b);
      const first = plain.options![0];
      const script = { ...(first as { script: Record<string, unknown> }).script, meta: { techniques: ['kill_slam'] } };
      return { ...plain, options: [{ ...first, script }] } as CandidatesAnswer;
    });
    return { ...made, studio: new DeviceStudio(made.deps) };
  }

  it('names each transition it made with its techniques and second, and the second this one plays at', async () => {
    setFlags({ ...ON, 'planner.mix_variety': true });
    const { studio, deps, renders } = mixRig([1, 2, 3]);
    studio.follow([at(1), at(2), at(3)], 0);
    await vi.waitFor(() => expect(renders).toHaveLength(1));
    renders[0].release();
    await vi.waitFor(() => expect(renders).toHaveLength(2));
    const asked = (deps.candidates as unknown as { mock: { calls: unknown[][] } }).mock.calls;
    // whole seconds, rounded half to even as Python rounds
    expect(asked[0].slice(0, 3)).toEqual([1, 2, { at: 100 }]);
    expect(asked[1].slice(0, 3)).toEqual([2, 3, {
      used_moves: { bass_swap_blend: 1 }, recent_moves: ['bass_swap_blend'],
      played: [{ move: 'bass_swap_blend', techniques: ['kill_slam'], at: 100 }], at: 200,
    }]);
    studio.dispose();
  });

  it('without it, names only the earlier moves, as before', async () => {
    const { studio, deps, renders } = mixRig([1, 2, 3]);
    studio.follow([at(1), at(2), at(3)], 0);
    await vi.waitFor(() => expect(renders).toHaveLength(1));
    renders[0].release();
    await vi.waitFor(() => expect(renders).toHaveLength(2));
    const asked = (deps.candidates as unknown as { mock: { calls: unknown[][] } }).mock.calls;
    expect(asked[0][2]).toBeUndefined();
    expect(asked[1][2]).toEqual({ used_moves: { bass_swap_blend: 1 }, recent_moves: ['bass_swap_blend'] });
    studio.dispose();
  });
});
