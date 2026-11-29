import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { TonalProfile } from '../../dsp/analysis/tonalProfile';
import { fadeSchedule, type SeamSchedule } from '../../dsp/seams';
import { LEAD_SECONDS, MAX_BYTES, TAIL_SECONDS } from './limits';
import { createTryBlend, fileProblem, lengthProblem, STOP_FADE_MS, type TryBlendParts } from './blendEngine';

// The engine is put together from doubles, so what is checked here is the wiring: the order things
// are asked in, that sound starts only from play(), and that nothing leaves or is kept.

const song = (name: string) => Object.assign(new File(['x'], name, { type: 'audio/mpeg' }), { arrayBuffer: async () => new ArrayBuffer(8) });
const buffer = (duration: number) => ({ duration, sampleRate: 44100, numberOfChannels: 2, length: duration * 44100 }) as unknown as AudioBuffer;
const profile = (key: string, mode: 'major' | 'minor', camelot: string): TonalProfile => ({ implementation: 'tonal-profile-v1', chroma: [], intro: [], outro: [], key, mode, confidence: 0.8, camelot, durationS: 200 });

function harness(overrides: { open?: unknown; schedule?: SeamSchedule } = {}) {
  const schedule: SeamSchedule = overrides.schedule ?? { implementation: 'test', kind: 'beatmatch', startSeconds: 180, windowSeconds: 30, events: [{ deck: 'b', kind: 'start', at: 180, sourceAt: 0 }], style: 'bass_swap_blend', bars: 16, why: 'The tempos match, so both play in time for 16 bars and trade the bass on a bar line.' };
  const state = { phase: 'idle', notice: '' };
  let at: { song_index: number; offset_ms: number; state: string } | null = null;
  const speaker = {
    decodedAt: vi.fn(async (index: number) => (index === 0 ? buffer(240) : buffer(200))),
    start: vi.fn(async (_index: number, offsetMs: number) => { state.phase = 'playing'; at = { song_index: 0, offset_ms: offsetMs, state: 'playing' }; }),
    stop: vi.fn(() => { state.phase = 'idle'; at = null; }),
    pause: vi.fn(() => { state.phase = 'paused'; }),
    resume: vi.fn(() => { state.phase = 'playing'; }),
    position: vi.fn(() => at),
    state: vi.fn(() => state),
    lastTransition: vi.fn(() => ({ kind: 'seam_schedule', implementation: 'test' })),
    dispose: vi.fn(),
  };
  const audio = { context: {}, wake: vi.fn(async () => true), hold: vi.fn(async () => undefined), watchWakeLock: vi.fn(), dispose: vi.fn() };
  let speakerOptions: { seam: (request: unknown) => Promise<SeamSchedule | null>; resolve: (index: number) => Promise<{ id: string } | null>; queueLength: () => number } | null = null;
  const engine = {
    openContext: vi.fn(() => overrides.open ?? audio),
    probe: vi.fn(async () => ({ ok: true, sampleRate: 44100, schedulingMisses: 0, blocks: 1 })),
    stretchEvidence: vi.fn(async () => null),
    roster: vi.fn(() => ({ get: () => ({ status: 'ready' }) })),
    createSpeaker: vi.fn((options: never) => { speakerOptions = options; return speaker; }),
    dispose: vi.fn(),
  };
  const workers: { listeners: ((event: { data: unknown }) => void)[]; terminate: () => void }[] = [];
  const spawnWorker = () => {
    const worker = { listeners: [] as ((event: { data: unknown }) => void)[], addEventListener: (_type: string, listen: (event: { data: unknown }) => void) => { worker.listeners.push(listen); }, terminate: vi.fn() };
    workers.push(worker);
    return worker as unknown as Worker;
  };
  const planner = vi.fn(async (_request: unknown) => schedule);
  const made: { options: { settingsFor(index: number): unknown; deviceId?: string | null; patient?: () => boolean } | null } = { options: null };
  const provider = {
    calibrateAnalysisInWorker: vi.fn(async ({ deviceId }: { deviceId: string }) => ({ implementation: 'analysis-worker-roundtrip-v1', deviceId, calibratedAt: 1, samples: 3, msPerBlock: 100, horizonS: 30 })),
    makeWorkerSeamProvider: vi.fn((options: never) => {
      made.options = options;
      const { workerFactory } = options as { workerFactory: () => Worker };
      return Object.assign(async (request: unknown) => {
        // the provider's own worker answers with the outgoing song's tempo, then the incoming one's
        workerFactory();
        const heard = workers[workers.length - 1];
        for (const bpm of [124, 126]) for (const listen of heard.listeners) listen({ data: { id: 1, tempo: { bpm, confidence: 0.9, ambiguous: false } } });
        return planner(request);
      }, { dispose: vi.fn() });
    }),
    abilitiesFrom: vi.fn(() => ({})),
    abilityOf: vi.fn(() => ({ ok: true })),
  };
  const levels = { of: vi.fn(async () => 0.8), dispose: vi.fn() };
  const parts = {
    createEngine: () => engine,
    createLevels: () => levels,
    provider,
    spawnWorker,
    decodeMono: vi.fn(async () => new Float32Array(4)),
    profile: vi.fn(async () => profile('A', 'minor', '8A')),
  } as unknown as TryBlendParts;
  const move = (songIndex: number, seconds: number) => { at = { song_index: songIndex, offset_ms: seconds * 1000, state: state.phase === 'paused' ? 'paused' : 'playing' }; };
  return { blend: createTryBlend(parts), engine, speaker, audio, provider, planner, levels, schedule, made, move, options: () => speakerOptions! };
}

describe('blending two of a visitor’s songs with nobody signed in (cloud.try_blend)', () => {
  // jsdom has no Worker; a browser that plays music has, and the device is measured through one
  beforeEach(() => { vi.useFakeTimers(); vi.stubGlobal('Worker', class {}); });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it('measures and plans with the member engine’s own parts, and makes no sound while it does', async () => {
    const { blend, engine, speaker, provider, planner, levels, made, options } = harness();
    const steps: string[] = [];
    const plan = await blend.prepare(song('one.mp3'), song('two.mp3'), (step) => steps.push(step));

    expect(steps).toEqual(['opening', 'reading', 'levels', 'planning', 'keys']);
    // the sound is opened as a press opens it, and the device is measured for this page only
    expect(engine.openContext).toHaveBeenCalledWith({ fromUserGesture: true });
    expect(provider.calibrateAnalysisInWorker).toHaveBeenCalledWith({ deviceId: 'try-blend' });
    // SelectaDJ picks the move, as it does for a new mix
    expect(made.options!.settingsFor(1)).toEqual({ move: 'auto' });
    expect(made.options!.patient!()).toBe(true);
    // each song is decoded once, through the cache the player reads, and planned at its own level
    expect(speaker.decodedAt).toHaveBeenCalledTimes(2);
    expect(levels.of).toHaveBeenCalledTimes(2);
    expect(planner).toHaveBeenCalledWith(expect.objectContaining({ fromIndex: 0, toIndex: 1, fromLevel: 0.8, toLevel: 0.8 }));
    // the readings are the provider's own tempo estimates and the measured keys
    expect(plan.from).toEqual({ name: 'one.mp3', seconds: 240, bpm: 124, key: { name: 'A minor', camelot: '8A' } });
    expect(plan.to).toMatchObject({ name: 'two.mp3', seconds: 200, bpm: 126 });
    expect(plan.schedule.style).toBe('bass_swap_blend');
    // the player reads the two chosen files and nothing else
    expect(options().queueLength()).toBe(2);
    expect((await options().resolve(0))!.id).toContain('one.mp3');
    expect(await options().resolve(2)).toBeNull();
    // never autoplay: nothing has started
    expect(speaker.start).not.toHaveBeenCalled();
  });

  it('sends nothing anywhere and keeps nothing in the browser', async () => {
    const fetched = vi.fn();
    vi.stubGlobal('fetch', fetched);
    const stored = vi.spyOn(Storage.prototype, 'setItem');
    const { blend } = harness();
    await blend.prepare(song('one.mp3'), song('two.mp3'), () => undefined);
    const end = blend.play(() => undefined);
    blend.stop();
    await end;
    blend.dispose();
    expect(fetched).not.toHaveBeenCalled();
    expect(stored).not.toHaveBeenCalled();
  });

  it('plays only when asked: a few seconds before the blend, the blend, a few after, then stops', async () => {
    const { blend, speaker, audio, schedule, move, options } = harness();
    await blend.prepare(song('one.mp3'), song('two.mp3'), () => undefined);
    const seen: { elapsed: number; total: number; mark: number; song: number }[] = [];
    const end = blend.play((progress) => seen.push(progress));
    // woken in the press, and started the lead before the blend
    expect(audio.wake).toHaveBeenCalledTimes(1);
    const from = schedule.startSeconds - LEAD_SECONDS;
    expect(speaker.start).toHaveBeenCalledWith(0, from * 1000, true);
    // the scheduler is handed the blend that was planned
    expect(await options().seam({})).toBe(schedule);
    const total = LEAD_SECONDS + schedule.windowSeconds + TAIL_SECONDS;
    expect(seen[0]).toMatchObject({ elapsed: 0, total, mark: LEAD_SECONDS, song: 0 });

    await vi.advanceTimersByTimeAsync(0);
    move(0, schedule.startSeconds + 5);
    await vi.advanceTimersByTimeAsync(100);
    expect(seen.at(-1)).toMatchObject({ elapsed: LEAD_SECONDS + 5, song: 0 });
    // the second song takes over, and its own clock carries the count on
    move(1, 40);
    await vi.advanceTimersByTimeAsync(100);
    move(1, 40 + total);
    await vi.advanceTimersByTimeAsync(100);
    expect(await end).toEqual({ finished: true, problem: null });
    expect(speaker.stop).toHaveBeenLastCalledWith(STOP_FADE_MS);
  });

  it('says so when the planned blend did not run, and never calls that a finished blend', async () => {
    const { blend, speaker, schedule, move } = harness();
    speaker.lastTransition.mockReturnValue({ kind: 'fallback_fade', implementation: 'test' });
    await blend.prepare(song('one.mp3'), song('two.mp3'), () => undefined);
    const end = blend.play(() => undefined);
    await vi.advanceTimersByTimeAsync(0);
    move(0, schedule.startSeconds + schedule.windowSeconds + TAIL_SECONDS + 1);
    await vi.advanceTimersByTimeAsync(100);
    expect(await end).toEqual({ finished: false, problem: 'The blend could not start in time on this device. Press play to try again.' });
  });

  it('pauses and carries on, and a stop ends the play without a problem', async () => {
    const { blend, speaker } = harness();
    expect(blend.togglePause()).toBe(false);
    await blend.prepare(song('one.mp3'), song('two.mp3'), () => undefined);
    const end = blend.play(() => undefined);
    await vi.advanceTimersByTimeAsync(0);
    expect(blend.togglePause()).toBe(false);
    expect(speaker.pause).toHaveBeenCalledTimes(1);
    expect(blend.togglePause()).toBe(true);
    expect(speaker.resume).toHaveBeenCalledTimes(1);
    blend.stop();
    expect(await end).toEqual({ finished: false, problem: null });
  });

  it('keeps a fade a fade: the plan carries the schedule as the engine made it', async () => {
    const faded = fadeSchedule(200, 0, 'no auto: its tempo confidence is low on the outgoing song');
    const { blend } = harness({ schedule: faded });
    const plan = await blend.prepare(song('one.mp3'), song('two.mp3'), () => undefined);
    expect(plan.schedule.kind).toBe('fade');
    expect(plan.schedule.reason).toContain('tempo confidence is low');
  });

  it('says why in plain words when the device cannot open the sound or a song cannot be used', async () => {
    const refused = harness({ open: { state: 'unsupported_here', reason: 'This browser has no Web Audio, so SelectaDJ cannot play here.' } });
    await expect(refused.blend.prepare(song('one.mp3'), song('two.mp3'), () => undefined)).rejects.toThrow('SelectaDJ could not open the sound on this device: This browser has no Web Audio, so SelectaDJ cannot play here.');
    expect(refused.engine.dispose).toHaveBeenCalled();

    const unread = harness();
    unread.speaker.decodedAt.mockImplementation(async (index: number) => (index === 0 ? buffer(240) : null) as AudioBuffer);
    await expect(unread.blend.prepare(song('one.mp3'), song('notes.txt'), () => undefined)).rejects.toThrow('The second song could not be read as audio. Choose a different file.');

    const short = harness();
    short.speaker.decodedAt.mockImplementation(async () => buffer(20));
    await expect(short.blend.prepare(song('one.mp3'), song('two.mp3'), () => undefined)).rejects.toThrow('The first song is under a minute long, which is too short to blend. Choose a longer song.');
    expect(short.planner).not.toHaveBeenCalled();

    expect(await harness().blend.play(() => undefined)).toEqual({ finished: false, problem: 'There is no blend ready to play yet.' });
  });

  it('refuses a file or a length this page cannot open, before any work', () => {
    const huge = Object.defineProperty(song('big.flac'), 'size', { value: MAX_BYTES + 1 });
    expect(fileProblem(huge, 'The first song')).toBe('The first song is larger than this page can open. Choose a smaller file.');
    expect(fileProblem(new File([], 'empty.mp3'), 'The second song')).toBe('The second song is empty. Choose another file.');
    expect(fileProblem(song('fine.mp3'), 'The first song')).toBeNull();
    expect(lengthProblem(16 * 60, 'The second song')).toMatch(/longer than 15 minutes/);
    expect(lengthProblem(180, 'The first song')).toBeNull();
  });

  it('lets everything go when the page leaves', async () => {
    const { blend, speaker, engine, levels } = harness();
    await blend.prepare(song('one.mp3'), song('two.mp3'), () => undefined);
    blend.dispose();
    expect(speaker.dispose).toHaveBeenCalled();
    expect(engine.dispose).toHaveBeenCalled();
    expect(levels.dispose).toHaveBeenCalled();
    expect(await blend.open()).toBe('This page has closed its sound. Reload to try again.');
  });
});
