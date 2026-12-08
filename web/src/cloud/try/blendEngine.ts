import { errorText } from '../../errors';
import * as provider from '../../dsp/seamProvider';
import type { WorkerSeamProvider } from '../../dsp/seamProvider';
import type { TonalProfile } from '../../dsp/analysis/tonalProfile';
import type { SeamSchedule } from '../../dsp/seams';
import type { AnalysisResponse } from '../../dsp/workers/analysisWorker';
import { analyseInWorker, spawnAnalysisWorker } from '../../dsp/workers/spawn';
import { createEngine, type BrowserSpeaker, type Engine, type EngineContext } from '../../engine';
import { createLevels, type Levels } from '../../engine/level';
import type { SeamRequest } from '../../engine/scheduler';
import { LEAD_SECONDS, MAX_BYTES, MAX_SECONDS, MIN_SECONDS, PROFILE_RATE, TAIL_SECONDS } from './limits';
import type { SongReading, TryPlan } from './blendWords';

/** One blend of two of a visitor's own songs, on the landing page, with no account (cloud.try_blend).
 *
 * This is the browser engine a signed-in member's mix plays through, put together the way the
 * Listening Room puts its own together (listening-room/audition.ts): the engine's context, probe,
 * limiter, scheduler and speaker (engine/), each song's level (engine/level.ts), and the seam
 * provider that measures tempo and beat in the analysis worker and scripts the move SelectaDJ
 * picks (dsp/seamProvider.ts, dsp/seamScript.ts 'auto'). Nothing here is a second analyser.
 *
 * What is different with nobody signed in:
 * - the two songs are the File objects the visitor chose, read with file.arrayBuffer() and decoded
 *   by this page's own audio context; no request is made with them and nothing is uploaded;
 * - nothing is written to this browser: the worker calibration that members keep between visits is
 *   measured again for this page and held in memory, and no song, measurement or answer is stored;
 * - the device chooses the move, as it does for every account whose planner is not asked.
 *
 * The key reading is the whole-song profile Harmonic matches measures (dsp/analysis/tonalProfile.ts,
 * the worker's `profile` task) from the same mono 22,050 Hz decode. It is shown as a measurement:
 * the move is picked from tempo and beat (dsp/seamScript.ts chooseMove), and the page says so.
 *
 * Sound only ever starts from play(), which the page calls from a press.
 */

export const STOP_FADE_MS = 600;
export const FOLLOW_MS = 100;
/** Held in memory for this page only; never written anywhere. */
const DEVICE_ID = 'try-blend';

export type PrepareStep = 'opening' | 'reading' | 'levels' | 'planning' | 'keys';

export type PlayProgress = {
  phase: 'loading' | 'playing' | 'paused';
  /** Seconds since the play began, on the music's own clock. */
  elapsed: number;
  total: number;
  /** Where the blend begins and how long it lasts, in the same seconds. */
  mark: number;
  window: number;
  /** Which of the two songs the listener is on. */
  song: 0 | 1;
};

export type PlayEnd = { finished: boolean; problem: string | null };

export type TryBlend = {
  /** Open the sound, from inside a press. Null, or a sentence saying why this device cannot. */
  open(): Promise<string | null>;
  /** Decode, measure and plan the blend from the first song into the second. Throws a sentence. */
  prepare(first: File, second: File, onStep: (step: PrepareStep) => void): Promise<TryPlan>;
  /** Play the prepared blend, from inside a press. */
  play(onProgress: (progress: PlayProgress) => void): Promise<PlayEnd>;
  /** Pause or carry on; true when it is now playing. */
  togglePause(): boolean;
  stop(): void;
  dispose(): void;
};

/** What the engine is made of here; every part can be swapped in a test. */
export type TryBlendParts = {
  createEngine?: typeof createEngine;
  createLevels?: typeof createLevels;
  provider?: Pick<typeof provider, 'makeWorkerSeamProvider' | 'calibrateAnalysisInWorker' | 'abilitiesFrom' | 'abilityOf'>;
  spawnWorker?: () => Worker;
  /** One mono channel of the file at PROFILE_RATE, for the key reading. */
  decodeMono?: (bytes: ArrayBuffer) => Promise<Float32Array>;
  profile?: (mono: Float32Array) => Promise<TonalProfile | null>;
};

const words = (problem: unknown) => (errorText(problem) || 'unknown reason');

/** A plain sentence for a song this page cannot blend, or null. */
export function fileProblem(file: File, which: string): string | null {
  if (file.size > MAX_BYTES) return `${which} is larger than this page can open. Choose a smaller file.`;
  if (file.size === 0) return `${which} is empty. Choose another file.`;
  return null;
}

export function lengthProblem(seconds: number, which: string): string | null {
  if (seconds > MAX_SECONDS) return `${which} is longer than 15 minutes, which is more than this page can blend. Choose a shorter song.`;
  if (seconds < MIN_SECONDS) return `${which} is under a minute long, which is too short to blend. Choose a longer song.`;
  return null;
}

async function monoAtProfileRate(bytes: ArrayBuffer): Promise<Float32Array> {
  const decoded = await new OfflineAudioContext(1, 1, PROFILE_RATE).decodeAudioData(bytes);
  const mono = new Float32Array(decoded.length);
  for (let channel = 0; channel < decoded.numberOfChannels; channel += 1) {
    const data = decoded.getChannelData(channel);
    for (let index = 0; index < data.length; index += 1) mono[index] += data[index] / decoded.numberOfChannels;
  }
  return mono;
}

export function createTryBlend(parts: TryBlendParts = {}): TryBlend {
  const seams = parts.provider ?? provider;
  const spawn = parts.spawnWorker ?? spawnAnalysisWorker;
  let engine: Engine | null = null;
  let audio: EngineContext | null = null;
  let speaker: BrowserSpeaker | null = null;
  let planner: WorkerSeamProvider | null = null;
  let levels: Levels | null = null;
  let keyWorker: Worker | null = null;
  let opening: Promise<string | null> | null = null;
  let disposed = false;
  let files: [File, File] | null = null;
  let plan: TryPlan | null = null;
  let schedule: SeamSchedule | null = null;
  // the tempo estimates the seam provider's own analysis came back with, in the order it asks:
  // the outgoing song, then the incoming one (dsp/seamProvider.ts prepare)
  let tempos: NonNullable<AnalysisResponse['tempo']>[] = [];
  let playing: { settle(finished: boolean, problem?: string | null): void } | null = null;

  const fileId = (index: number, file: File) => `try-${index}-${file.name}-${file.size}-${file.lastModified}`;

  const open = (): Promise<string | null> => {
    if (disposed) return Promise.resolve('This page has closed its sound. Reload to try again.');
    if (opening) return opening;
    const made = (parts.createEngine ?? createEngine)();
    // opened here, in the press, before anything is awaited (autoplay rules)
    const opened = made.openContext({ fromUserGesture: true });
    opening = (async () => {
      if ('state' in opened) throw new Error(opened.reason);
      const probe = await made.probe(opened.context);
      if (!probe.ok) throw new Error(probe.reason);
      const calibration = typeof Worker === 'undefined' ? null : await seams.calibrateAnalysisInWorker({ deviceId: DEVICE_ID });
      const stretch = await made.stretchEvidence();
      const evidence = calibration ? { calibration, deviceId: DEVICE_ID, atFloor: false, deadlineMisses: 0 } : null;
      const roster = made.roster({ probe, workerBudget: evidence, stretch });
      planner = seams.makeWorkerSeamProvider({
        // SelectaDJ picks the move, as it does for a new mix (cloud/browserMoves.ts)
        settingsFor: () => ({ move: 'auto' }),
        sourceOf: () => 'device',
        calibration,
        deviceId: DEVICE_ID,
        // the blend is planned before anything plays, so a slow moment is waited for
        patient: () => true,
        abilities: () => seams.abilitiesFrom((feature) => roster.get(feature)),
        sourceSafe: (source) => seams.abilityOf((feature) => roster.get(feature), `seam_source_${source}`),
        workerFactory: () => {
          const worker = spawn();
          worker.addEventListener('message', (event: MessageEvent<AnalysisResponse>) => { if (event.data?.tempo) tempos.push(event.data.tempo); });
          return worker;
        },
      });
      levels = (parts.createLevels ?? createLevels)();
      audio = opened;
      engine = made;
      speaker = made.createSpeaker({
        audio: opened,
        probe,
        resolve: async (index) => {
          const file = files?.[index];
          return file ? { id: fileId(index, file), data: () => file.arrayBuffer() } : null;
        },
        queueLength: () => (files ? 2 : 0),
        seam: Object.assign(async (_request: SeamRequest) => schedule, { dispose: () => planner?.dispose() }),
        planAhead: () => true,
        level: (buffer) => levels!.of(buffer),
      });
      return null;
    })().catch((problem) => {
      made.dispose();
      opening = null;
      return `SelectaDJ could not open the sound on this device: ${words(problem)}`;
    });
    return opening;
  };

  const keyOf = async (file: File): Promise<TonalProfile | null> => {
    try {
      const mono = await (parts.decodeMono ?? monoAtProfileRate)(await file.arrayBuffer());
      if (parts.profile) return await parts.profile(mono);
      keyWorker ??= spawn();
      const answer = await analyseInWorker(keyWorker, mono, PROFILE_RATE, ['profile'], { owned: true, timeoutMs: 60_000 });
      return answer.profile && !answer.error ? answer.profile : null;
    } catch {
      // a key that could not be read is left out; the blend itself never waits on it
      keyWorker?.terminate();
      keyWorker = null;
      return null;
    }
  };

  const prepare = async (first: File, second: File, onStep: (step: PrepareStep) => void): Promise<TryPlan> => {
    for (const [file, which] of [[first, 'The first song'], [second, 'The second song']] as const) {
      const problem = fileProblem(file, which);
      if (problem) throw new Error(problem);
    }
    onStep('opening');
    const problem = await open();
    if (problem) throw new Error(problem);
    if (!speaker || !planner || !levels) throw new Error('The sound is not open. Press Blend again.');
    playing?.settle(false);
    speaker.stop(0);
    files = [first, second];
    plan = null;
    schedule = null;
    onStep('reading');
    // decoded through the cache the player reads, so each song is decoded once for both
    const [from, to] = await Promise.all([speaker.decodedAt(0), speaker.decodedAt(1)]);
    if (!from) throw new Error('The first song could not be read as audio. Choose a different file.');
    if (!to) throw new Error('The second song could not be read as audio. Choose a different file.');
    const short = lengthProblem(from.duration, 'The first song') ?? lengthProblem(to.duration, 'The second song');
    if (short) throw new Error(short);
    onStep('levels');
    const [fromLevel, toLevel] = await Promise.all([levels.of(from), levels.of(to)]);
    onStep('planning');
    tempos = [];
    const made = await planner({ fromIndex: 0, from, toIndex: 1, to, fromLevel, toLevel });
    const heard = tempos.slice(0, 2);
    onStep('keys');
    const [firstKey, secondKey] = await Promise.all([keyOf(first), keyOf(second)]);
    if (disposed) throw new Error('This page has closed its sound.');
    const reading = (file: File, seconds: number, tempo: (typeof heard)[number] | undefined, key: TonalProfile | null): SongReading => ({
      name: file.name,
      seconds,
      bpm: tempo && tempo.bpm > 0 ? tempo.bpm : null,
      key: key ? { name: `${key.key} ${key.mode}`, camelot: key.camelot } : null,
    });
    schedule = made;
    plan = {
      // the words read the schedule without its audio (dsp/seamProvider.ts recordable)
      schedule: provider.recordable(made),
      from: reading(first, from.duration, heard[0], firstKey),
      to: reading(second, to.duration, heard[1], secondKey),
    };
    return plan;
  };

  const play = (onProgress: (progress: PlayProgress) => void): Promise<PlayEnd> => {
    const ready = plan;
    const made = schedule;
    if (!speaker || !audio || !ready || !made || disposed) return Promise.resolve({ finished: false, problem: 'There is no blend ready to play yet.' });
    // asked for in the press itself, before anything is awaited
    void audio.wake();
    playing?.settle(false);
    const from = Math.max(0, made.startSeconds - LEAD_SECONDS);
    const mark = made.startSeconds - from;
    const total = mark + made.windowSeconds + TAIL_SECONDS;
    const player = speaker;
    onProgress({ phase: 'loading', elapsed: 0, total, mark, window: made.windowSeconds, song: 0 });
    return new Promise<PlayEnd>((done) => {
      let timer = 0;
      let started = false;
      let settled = false;
      let lastOnFirst = 0;
      let handedAt: number | null = null;
      let secondAtHand = 0;
      const settle = (finished: boolean, problem: string | null = null) => {
        if (settled) return;
        settled = true;
        window.clearInterval(timer);
        if (playing === mine) playing = null;
        player.stop(STOP_FADE_MS);
        done({ finished, problem });
      };
      const mine = { settle };
      playing = mine;
      const follow = () => {
        if (playing !== mine) return settle(false);
        const at = player.position();
        if (!at) {
          if (started && player.state().phase === 'idle') settle(false, player.state().notice || 'The sound stopped before the blend finished.');
          return;
        }
        started = true;
        const seconds = at.offset_ms / 1000;
        let elapsed: number;
        if (at.song_index === 0) {
          elapsed = seconds - from;
          lastOnFirst = elapsed;
        } else {
          if (handedAt === null) {
            handedAt = lastOnFirst;
            secondAtHand = seconds;
          }
          elapsed = handedAt + (seconds - secondAtHand);
        }
        onProgress({ phase: at.state === 'paused' ? 'paused' : 'playing', elapsed: Math.max(0, elapsed), total, mark, window: made.windowSeconds, song: at.song_index === 0 ? 0 : 1 });
        if (elapsed < total) return;
        // only the blend that was planned counts as played: the engine says which transition ran
        const ran = player.lastTransition()?.kind === 'seam_schedule';
        settle(ran, ran ? null : 'The blend could not start in time on this device. Press play to try again.');
      };
      timer = window.setInterval(follow, FOLLOW_MS);
      void player.start(0, Math.round(from * 1000), true).catch((problem) => settle(false, words(problem)));
    });
  };

  return {
    open,
    prepare,
    play,
    togglePause() {
      if (!speaker || !playing) return false;
      const phase = speaker.state().phase;
      if (phase === 'playing') {
        speaker.pause();
        return false;
      }
      if (phase === 'paused') {
        speaker.resume();
        return true;
      }
      return phase === 'loading';
    },
    stop() {
      playing?.settle(false);
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      playing?.settle(false);
      speaker?.dispose();
      engine?.dispose();
      levels?.dispose();
      keyWorker?.terminate();
      keyWorker = null;
      files = null;
      plan = null;
      schedule = null;
    },
  };
}
