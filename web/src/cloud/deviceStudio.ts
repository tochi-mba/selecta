import { makeSeam, type HeardSpans, type MadeSeam, type MakerRender, type MakerStems, type NoSeam, type RankedOption } from '../dsp/render/seamMaker';
import { POCKET_REACH, POCKET_REACH_WIDE, rendererId, SIGNALSMITH_WARP_ID } from '../dsp/render/ids';
import { SAMPLE_RATE } from '../dsp/render/script';
import { RenderSpeedGate } from '../dsp/render/speedGate';
import { optionFromJson, MAX_REPAIRS } from '../dsp/render/repair';
import { seamWorkStarted } from '../dsp/seamWork';
import { STRETCH_IMPLEMENTATION } from '../dsp/stretchLimits';
import { namedWindowsInJson, type NamedWindow, type Voice } from '../dsp/stems/named';
import { observable, type Observable } from '../dsp/stems/observable';
import { flagListed } from '../flags';
import { planningOn } from './accountFacts';
import type { ClipKey, ClipStore } from './clipStore';
import { roundHalfEven } from '../dsp/analysis/numeric';
import { mixVarietyOn, RECENT_MOVES, type PlayedSeam } from './cloudSeams';
import { clipMemoryBudget, overBudget, withoutAudio, type Holding } from './studioBook';
import { leaveAfterFor, startsInside } from './studioLeave';
import { keepable, mayRetry, nextFailure, retryable, type Failure } from './studioRetry';

/** Rendering transitions ahead, in play order (cloud.device_render, ADR-0479;
 * docs/engineering/device-studio-playback.md).
 *
 * While a mix plays, the studio prepares the seam out of the playing song first, then the one
 * after it: two ahead at most, one at a time, in one render worker. Each is the seam maker's loop
 * (dsp/render/seamMaker.ts) over the account planner's options for that pair, from the very
 * decoded audio the speaker will play, at the levels it plays them. A finished clip is kept in
 * memory while its seam is one of the next two, and on the device (clipStore.ts) for next time,
 * when it passed its checks or was a near miss (studioRetry.ts). All clip audio in memory, the
 * seams in hand and the Seam Inspector's book, is bounded by bytes, played clips going first
 * (studioBook.ts, engine audit D9).
 *
 * A seam that could not be made is tried again after a bounded backoff, and a new planner answer
 * clears its failures (studioRetry.ts, D2). Every take is timed, and a device that renders too
 * slowly to have clips ready in time makes none (dsp/render/speedGate.ts, D10). A pair whose
 * planned start falls inside the clip that brings its first song in is asked again with that
 * clip's end as `leave_after` (studioLeave.ts, the browser half of C1).
 *
 * When the order changes, preparation for a seam that no longer comes is dropped, its render
 * abandoned. The seam provider asks `clipFor` when it plans a seam: a clip ready in time is played;
 * anything else answers null at once or when the wait runs out, and the seam plays as it does
 * today. Nobody ever waits on a render to hear a song: the wait is spent while the outgoing song
 * plays, and it is bounded by the time left before the transition.
 *
 * With stems on this device (`StudioDeps.stems`), an option that names stem windows (a mashup's
 * voice, vocals out) has them split here from the same decodes: the best-ranked such option's
 * windows start splitting as soon as the planner answers, while the options before it are tried.
 * Every take's audit hears who sings: from those voices, or from the stems the player split ahead
 * for the next transitions, A's last stretch and B's first (D4).
 */

/** The studio's options whose stem windows start splitting when the planner answers. */
export const SPLIT_AHEAD_OPTIONS = 3;

/** Seams prepared ahead of the playing song: the next one, then the one after. */
export const SEAMS_AHEAD = 2;
/** One seam's whole loop (every take, the cut) may take at most this long. */
export const SEAM_BUDGET_MS = 120_000;
/** Seams a waiting request needs (T-20261126-a246), prepared after the play order's own. */
export const REQUEST_SEAMS = 4;
/** Clips made in this visit kept to be inspected (T-20261126-827e), newest last; their audio is
 * bounded by bytes besides (studioBook.ts). */
export const BOOK_KEPT = 16;
/** A clip's length when a seam's own is not known yet, for whether one take fits a wait. */
export const TYPICAL_CLIP_SECONDS = 30;

/** A clip this device holds, with the planner's answer it was made from, for the Seam Inspector. */
export type Booked = { made: MadeSeam; answer: CandidatesAnswer };
/** Who asked for seams beyond the play order's own: the request look or the Seam Inspector. */
export type Asker = 'requests' | 'inspector';

/** With the flag named on by the server, and planning from the account on. */
export const deviceRenderOn = (): boolean => flagListed('cloud.device_render') && planningOn();

/** The same with the warp stretcher in use now: Signalsmith Stretch's id with
 * `render.device_stretch` named on (warpSignalsmith.ts), so a clip kept with one stretcher is never
 * served as the other's. */
export const studioImplementation = (): string => {
  // the wider pocket nudge (`render.pocket_reach`) names itself after the renderer, as the worker does
  const renderer = rendererId(flagListed('render.pocket_reach') ? POCKET_REACH_WIDE : POCKET_REACH);
  return `${renderer}+${flagListed('render.device_stretch') ? SIGNALSMITH_WARP_ID : STRETCH_IMPLEMENTATION}`;
};

type CueJson = [number, number, string, number, number];
export type OptionJson = { move: string; bars: number; exit_cue: CueJson; entry_cue: CueJson };
type Entry = { index: number; option: OptionJson; script?: unknown; has_script?: boolean; reasons?: string[] };
/** `POST /api/planning/candidates`, as far as the studio reads it. */
export type CandidatesAnswer = { max_repairs?: number; fingerprint?: string; options?: Entry[]; fallback?: Entry | null };

/** A song at a mix position, playing from this device's own file. */
export type StudioSong = { songId: number; sha: string };
type Audio = AudioBuffer;
/** What `clipFor` is handed by the seam provider: the pair, decoded, and the levels it plays at. */
export type ClipAsk = {
  a: StudioSong; b: StudioSong; from: Audio; to: Audio; levels: { a: number; b: number };
  /** Where native A takes over from the clip before this one, in A's seconds, when the asker knows
   * it (the export joins its own clips); otherwise the studio reads it from the play order. */
  enteredUntil?: number | null;
};

/** The mix around a pair the planner is asked about: the moves this studio made before it, and
 * with planner.mix_variety each of those transitions as the technique ledger keeps it (`played`)
 * and the second of the mix this one plays at (`at`), which the finishing passes space their
 * tricks by (`planner_core.finish.in_mix`). */
export type VarietyContext = { used_moves?: Record<string, number>; recent_moves?: string[]; played?: PlayedSeam[]; at?: number };

/** The device's stems, for the studio (cloud/studioStems.ts). */
export type StudioStems = {
  /** Why no stem can be split on this device now, or null. */
  cannotSplit(): string | null;
  /** A window's voice, split here from the song's decode when it never was; null when it can't be. */
  voice(song: StudioSong, audio: Audio, window: NamedWindow, signal?: AbortSignal): Promise<Voice | null>;
  /** Singing in the stretch of a song the player split ahead (its last or first), from the cache
   * only, never split for this; null when there is none. */
  heard?(song: StudioSong, part: 'tail' | 'head'): Promise<HeardSpans | null>;
  /** Stop every split and let go of every voice. */
  clear?(): void;
};

export type StudioDeps = {
  /** The planner's answer for a pair, with scripts; null when it cannot be had. `leaveAfter`: the
   * previous seam's end in A when the first answer started inside it (studioLeave.ts). */
  candidates(a: number, b: number, variety?: VarietyContext, leaveAfter?: number): Promise<CandidatesAnswer | null>;
  /** One more option's script, by index (`candidates/script`), asked as its answer was. */
  script(a: number, b: number, index: number, fingerprint: string, variety?: VarietyContext, leaveAfter?: number): Promise<unknown | null>;
  /** Whether both songs are measured here and in the account. */
  measured(a: StudioSong, b: StudioSong): Promise<boolean>;
  /** The decoded song at a mix position, the speaker's own (the same decode it plays). */
  audio(index: number): Promise<Audio | null>;
  /** A song not in the mix yet (a request), decoded the way the speaker decodes. */
  songAudio?(song: StudioSong): Promise<Audio | null>;
  /** The level a decoded song plays at. */
  level(audio: Audio): Promise<number>;
  render: MakerRender;
  store?: ClipStore | null;
  now?: () => number;
  /** One line per seam, in development. */
  log?: (line: string) => void;
  /** Called once when the studio is disposed (ends the render worker). */
  stop?: () => void;
  /** The second of the mix at which the song at a position would end if every song played whole
   * (a hosted mix's clock, hosted_mix_seams.py), or null when not known. */
  mixSecond?(index: number): number | null;
  /** Told of each clip accepted, made now or kept from before, to tell the account about it in
   * the background (seamReports.ts). Never awaited. */
  report?: (pair: { a: number; b: number }, made: MadeSeam, answer: CandidatesAnswer) => void;
  /** The stems this device splits; absent or null when none. */
  stems?: StudioStems | null;
  /** This device's render speed (D10); measured from every take by default. */
  speed?: RenderSpeedGate | null;
  /** The bytes of clip audio held in memory (D9); this device's bound by default. */
  memoryBytes?: number;
};

type Job = {
  key: string;
  a: StudioSong;
  b: StudioSong;
  levels: { a: number; b: number } | null;
  controller: AbortController;
  result: Promise<MadeSeam | NoSeam>;
  done: MadeSeam | NoSeam | null;
  /** The planner answer's fingerprint it was made from, for its failures' version. */
  version?: string;
  /** When it finished, for the memory bound's order. */
  age?: number;
  /** Its audio was let go for the memory bound: asked for, it is made again (from the device's
   * store when kept there). */
  evicted?: boolean;
  /** The previous seam's end in A as the asker gave it (ClipAsk), for the planner's answer. */
  enteredUntil?: number | null;
};

/** What the studio is doing, for the Activity drawer (T-20261126-36c7): the seam in hand, how many
 * more are wanted, and how many this visit has made. */
export type StudioActivity = { making: { a: number; b: number; forRequest: boolean } | null; waiting: number; made: number };

type Wanted = { key: string; a: StudioSong; b: StudioSong; fromIndex?: number; toIndex?: number; forRequest?: boolean };

const pairKey = (a: StudioSong, b: StudioSong) => `${a.sha}>${b.sha}`;
const sameLevels = (one: { a: number; b: number }, two: { a: number; b: number }) => Math.fround(one.a) === Math.fround(two.a) && Math.fround(one.b) === Math.fround(two.b);
const wait = (ms: number) => new Promise<null>((done) => setTimeout(() => done(null), Math.max(0, ms)));

/** The answer's options as the seam maker takes them, scripts as JSON text. */
export function rankedFrom(answer: CandidatesAnswer): { options: RankedOption[]; fallback: { option: ReturnType<typeof optionFromJson>; script: string | null } | null } {
  const text = (entry: Entry): string | null | undefined => {
    if (entry.has_script === false) return null;
    if (entry.script && typeof entry.script === 'object') return JSON.stringify(entry.script);
    return undefined;
  };
  const options = (answer.options ?? []).map((entry, place) => ({
    index: Number.isInteger(entry.index) ? entry.index : place,
    option: optionFromJson(entry.option as unknown as Record<string, unknown>),
    script: text(entry),
  }));
  const fallback = answer.fallback ? { option: optionFromJson(answer.fallback.option as unknown as Record<string, unknown>), script: text(answer.fallback) ?? null } : null;
  return { options, fallback };
}

export class DeviceStudio {
  private wanted: Wanted[] = [];
  private ordered: Wanted[] = [];
  private readonly asks = new Map<Asker, Wanted[]>();
  private requested: Wanted[] = [];
  private readonly book = new Map<string, Booked>();
  private readonly usedMoves: Record<string, number> = {};
  private readonly recentMoves: string[] = [];
  /** Each transition this studio made, as the technique ledger keeps it (planner.mix_variety). */
  private readonly playedSeams: PlayedSeam[] = [];
  private readonly pairVariety = new Map<string, VarietyContext | undefined>();
  private made = 0;
  private readonly activity = observable<StudioActivity>({ making: null, waiting: 0, made: 0 });
  /** What the studio is doing now, read by the Activity drawer. */
  readonly state: Observable<StudioActivity> = this.activity;
  private jobs = new Map<string, Job>();
  private running: Job | null = null;
  private disposed = false;
  private readonly asked = new Map<string, Promise<CandidatesAnswer | null>>();
  /** The `leave_after` each answer was asked with, for its scripts (studioLeave.ts). */
  private readonly answerLeave = new WeakMap<CandidatesAnswer, number>();
  /** The play order last followed, for the seam before each wanted one. */
  private order: readonly (StudioSong | null)[] = [];
  private readonly failures = new Map<string, Failure>();
  private readonly retries = new Set<ReturnType<typeof setTimeout>>();
  private readonly bookAge = new Map<string, number>();
  private stamp = 0;
  private readonly now: () => number;
  private readonly log: (line: string) => void;
  private readonly speed: RenderSpeedGate | null;
  private readonly memoryBytes: number;

  constructor(private readonly deps: StudioDeps) {
    this.now = deps.now ?? (() => Date.now());
    this.log = deps.log ?? (() => undefined);
    this.speed = deps.speed === undefined ? new RenderSpeedGate(studioImplementation()) : deps.speed;
    this.memoryBytes = deps.memoryBytes ?? clipMemoryBudget();
  }

  /** Why this device makes no clips now (too slow to have them in time), or null. */
  refusal(): string | null {
    return this.speed?.refusal() ?? null;
  }

  private currentVariety(a: number, b: number): VarietyContext | undefined {
    const at = mixVarietyOn() ? this.mixAt(a, b) : null;
    const played = mixVarietyOn() ? this.playedSeams.slice(-RECENT_MOVES) : [];
    if (!this.recentMoves.length && at === null) return undefined;
    return {
      ...(this.recentMoves.length ? { used_moves: { ...this.usedMoves }, recent_moves: this.recentMoves.slice(-RECENT_MOVES) } : {}),
      ...(played.length ? { played } : {}),
      ...(at === null ? {} : { at }),
    };
  }

  /** The whole second of the mix the seam from `a` into `b` plays at, when the play order wants it
   * and the mix's song lengths are known; null otherwise. */
  private mixAt(a: number, b: number): number | null {
    const seam = this.ordered.find((one) => one.a.songId === a && one.b.songId === b);
    const second = seam?.fromIndex === undefined ? null : this.deps.mixSecond?.(seam.fromIndex) ?? null;
    return second !== null && Number.isFinite(second) ? roundHalfEven(second) : null;
  }

  /** The planner's answer for a pair, asked once while the pair is wanted. When its top choice
   * starts inside the clip that brings A in, it is asked again from that clip's end (C1). */
  candidates(a: number, b: number, enteredUntil?: number | null): Promise<CandidatesAnswer | null> {
    const first = this.askPlanner(a, b);
    const until = enteredUntil === undefined ? this.enteredUntil(a, b) : enteredUntil;
    if (until === null) return first;
    return first.then((answer) => (answer && startsInside(answer, until)
      ? this.askPlanner(a, b, leaveAfterFor(until)).then((again) => again ?? answer)
      : answer));
  }

  private askPlanner(a: number, b: number, leaveAfter?: number): Promise<CandidatesAnswer | null> {
    const key = leaveAfter === undefined ? `${a}>${b}` : `${a}>${b}@${leaveAfter}`;
    let found = this.asked.get(key);
    if (!found) {
      const pair = `${a}>${b}`;
      const variety = this.pairVariety.has(pair) ? this.pairVariety.get(pair) : this.currentVariety(a, b);
      this.pairVariety.set(pair, variety);
      // no answer is dropped from the cache just below, so the next ask tries again
      found = (leaveAfter === undefined ? this.deps.candidates(a, b, variety) : this.deps.candidates(a, b, variety, leaveAfter)).catch(() => null);
      this.asked.set(key, found);
      void found.then((answer) => {
        if (!answer) this.asked.delete(key);
        else if (leaveAfter !== undefined) this.answerLeave.set(answer, leaveAfter);
      });
      while (this.asked.size > 8) this.asked.delete(this.asked.keys().next().value as string);
      while (this.pairVariety.size > 16) this.pairVariety.delete(this.pairVariety.keys().next().value as string);
    }
    return found;
  }

  /** Where native A takes over from the clip this device made into it, in A's seconds, when the
   * seam from `a` into `b` is one the play order wants and the seam before it has a clip; null
   * when not known (the first answer then stands). */
  private enteredUntil(a: number, b: number): number | null {
    const seam = this.ordered.find((one) => one.a.songId === a && one.b.songId === b);
    if (!seam || seam.fromIndex === undefined || seam.fromIndex < 1) return null;
    const before = this.order[seam.fromIndex - 1];
    if (!before) return null;
    const job = this.jobs.get(pairKey(before, seam.a))?.done;
    const made = job?.status === 'clip' ? job : this.book.get(`${before.songId}>${a}`)?.made;
    if (!made) return null;
    const until = made.rendered.bEndSample / made.rendered.sampleRate;
    return Number.isFinite(until) ? until : null;
  }

  /** The play order (a song per position, null where it is not this device's own file) and the
   * position playing. Seams that no longer come are dropped; the next ones are prepared. */
  follow(order: readonly (StudioSong | null)[], playing: number): void {
    if (this.disposed) return;
    this.order = order;
    const wanted: Wanted[] = [];
    if (deviceRenderOn() && !this.refusal()) {
      for (let step = 0; step < SEAMS_AHEAD; step += 1) {
        const a = order[playing + step];
        const b = order[playing + step + 1];
        if (a && b && a.sha !== b.sha) wanted.push({ key: pairKey(a, b), fromIndex: playing + step, toIndex: playing + step + 1, a, b });
      }
    }
    this.ordered = wanted;
    this.settle();
  }

  /** The seams the waiting requests' placements need (T-20261126-a246), made after the play
   * order's own so the music in hand always comes first. Replaces the last list given. */
  prepareFor(pairs: readonly { a: StudioSong; b: StudioSong }[], asker: Asker = 'requests'): void {
    if (this.disposed) return;
    const wanted: Wanted[] = [];
    if (deviceRenderOn() && this.deps.songAudio && !this.refusal()) {
      for (const { a, b } of pairs) {
        if (a.sha === b.sha || wanted.some((one) => one.key === pairKey(a, b))) continue;
        wanted.push({ key: pairKey(a, b), a, b, forRequest: true });
        if (wanted.length >= REQUEST_SEAMS) break;
      }
    }
    this.asks.set(asker, wanted);
    // the inspector's ask (a member waiting on it) before the request look's
    const all = [...(this.asks.get('inspector') ?? []), ...(this.asks.get('requests') ?? [])];
    this.requested = all.filter((seam, at) => all.findIndex((one) => one.key === seam.key) === at);
    this.settle();
  }

  /** The clip this device made or kept for two songs in this visit, with the planner's answer. */
  madeFor(a: number, b: number): Booked | null {
    return this.book.get(`${a}>${b}`) ?? null;
  }

  private keep(pair: { a: number; b: number }, made: MadeSeam, answer: CandidatesAnswer): void {
    const key = `${pair.a}>${pair.b}`;
    const alreadyBooked = this.book.has(key);
    this.book.delete(key);
    this.book.set(key, { made, answer });
    this.bookAge.set(key, (this.stamp += 1));
    if (!alreadyBooked && made.move) {
      this.usedMoves[made.move] = (this.usedMoves[made.move] ?? 0) + 1;
      this.recentMoves.push(made.move);
      if (this.recentMoves.length > 16) this.recentMoves.shift();
      this.playedSeams.push({ move: made.move, techniques: [...(made.techniques ?? [])], at: this.mixAt(pair.a, pair.b) });
      if (this.playedSeams.length > RECENT_MOVES) this.playedSeams.shift();
    }
    while (this.book.size > BOOK_KEPT) {
      const gone = this.book.keys().next().value as string;
      this.book.delete(gone);
      this.bookAge.delete(gone);
    }
    this.trim();
  }

  /** Let go of clip audio until what is held fits the byte bound (studioBook.ts): clips whose seam
   * has played or is not coming first, then a request's, then the seam after next; never the next. */
  private trim(): void {
    const rank = new Map<string, number>();
    this.ordered.forEach((seam, at) => rank.set(seam.key, at === 0 ? Infinity : 2));
    for (const seam of this.requested) if (!rank.has(seam.key)) rank.set(seam.key, 1);
    const holdings: Holding[] = [];
    const heldBy = new Map<MadeSeam, number>();
    for (const [key, job] of this.jobs) {
      if (job.done?.status !== 'clip' || job.evicted) continue;
      const order = rank.get(key) ?? 0;
      heldBy.set(job.done, order);
      holdings.push({ id: `job ${key}`, made: job.done, rank: order, age: job.age ?? 0 });
    }
    for (const [key, booked] of this.book) {
      holdings.push({ id: `book ${key}`, made: booked.made, rank: heldBy.get(booked.made) ?? 0, age: this.bookAge.get(key) ?? 0 });
    }
    for (const id of overBudget(holdings, this.memoryBytes)) {
      const space = id.indexOf(' ');
      const [kind, key] = [id.slice(0, space), id.slice(space + 1)];
      if (kind === 'book') {
        const booked = this.book.get(key);
        if (booked) this.book.set(key, { ...booked, made: withoutAudio(booked.made) });
      } else {
        const job = this.jobs.get(key);
        if (job?.done?.status === 'clip') {
          job.done = withoutAudio(job.done);
          job.evicted = true;
        }
      }
    }
  }

  /** Whether this device holds a finished clip for the pair, made in this visit. */
  holds(a: StudioSong, b: StudioSong): boolean {
    const job = this.jobs.get(pairKey(a, b));
    return job?.done?.status === 'clip' && !job.evicted;
  }

  private settle(): void {
    const ordered = new Set(this.ordered.map((seam) => seam.key));
    this.wanted = [...this.ordered, ...this.requested.filter((seam) => !ordered.has(seam.key))];
    const keep = new Set(this.wanted.map((seam) => seam.key));
    for (const [key, job] of this.jobs) {
      if (keep.has(key)) continue;
      job.controller.abort();
      this.jobs.delete(key);
    }
    for (const key of this.failures.keys()) if (!keep.has(key)) this.failures.delete(key);
    this.trim();
    // the mix's own next transition comes before a request's: a request's render gives way
    const run = this.running;
    if (run && !ordered.has(run.key) && this.ordered.some((seam) => !this.jobs.has(seam.key))) run.controller.abort();
    this.pump();
    this.tell();
  }

  /** The seam to start now: the first wanted with no work, the mix's own before a request's. */
  private first(): Wanted | undefined {
    return this.wanted.find((seam) => !this.jobs.has(seam.key));
  }

  /** The Activity drawer's view: the seam rendering now and the wanted ones with no work yet. */
  private tell(): void {
    const job = this.running;
    const seam = job ? this.wanted.find((one) => one.key === job.key) : undefined;
    this.activity.set({
      making: job ? { a: job.a.songId, b: job.b.songId, forRequest: !!seam?.forRequest } : null,
      waiting: this.wanted.filter((one) => !this.jobs.has(one.key)).length,
      made: this.made,
    });
  }

  /** A clip for this seam made from these very songs at these levels, or null: at once when there
   * is none, or once `waitMs` runs out. The seam then plays as it would without one. */
  async clipFor(ask: ClipAsk, waitMs: number): Promise<MadeSeam | NoSeam | null> {
    if (this.disposed || !deviceRenderOn()) return null;
    const slow = this.refusal();
    if (slow) return { status: 'none', reason: slow, attempts: [], tookMs: 0, implementation: studioImplementation() };
    const key = pairKey(ask.a, ask.b);
    let job = this.jobs.get(key);
    if (job?.done?.status === 'clip' && !sameLevels(job.done.rendered.levels, ask.levels)) job = undefined;
    if (job && job.levels && !sameLevels(job.levels, ask.levels)) job = undefined;
    // a clip whose audio was let go is made again (from the store when kept), a failure once its
    // backoff has passed
    if (job?.evicted || (job?.done?.status === 'none' && mayRetry(this.failures.get(key), this.now()))) job = undefined;
    if (!job) {
      if (waitMs <= 0) return null;
      // a seam this device cannot make within the wait is not started: a promise it cannot keep
      const take = this.speed?.expectedMs(TYPICAL_CLIP_SECONDS) ?? null;
      if (take !== null && take > waitMs) return null;
      // the seam that plays next comes first: whatever renders further ahead gives way
      this.running?.controller.abort();
      job = this.start(key, ask.a, ask.b, { from: ask.from, to: ask.to, levels: ask.levels }, ask.enteredUntil);
    }
    const outcome = job.done ?? await Promise.race([job.result, wait(waitMs)]);
    return outcome;
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    for (const timer of this.retries) clearTimeout(timer);
    this.retries.clear();
    this.deps.stop?.();
    this.deps.stems?.clear?.();
    for (const job of this.jobs.values()) job.controller.abort();
    this.jobs.clear();
    this.wanted = [];
    this.ordered = [];
    this.requested = [];
    this.asks.clear();
    this.book.clear();
    this.running = null;
    this.tell();
  }

  /** A seam that failed: noted with its version, and dropped again once its backoff has passed so
   * it is made again then (at most MAX_TRIES makings in a visit). */
  private failedAt(job: Job): void {
    const failure = nextFailure(this.failures.get(job.key), job.version ?? '', this.now());
    this.failures.set(job.key, failure);
    // the planner is asked again on the next try: a new answer may be a new version
    const pair = `${job.a.songId}>${job.b.songId}`;
    for (const key of [...this.asked.keys()]) if (key === pair || key.startsWith(`${pair}@`)) this.asked.delete(key);
    if (failure.retryAt === null) return;
    const timer = setTimeout(() => {
      this.retries.delete(timer);
      if (this.disposed || this.jobs.get(job.key) !== job) return;
      this.jobs.delete(job.key);
      this.settle();
    }, Math.max(0, failure.retryAt - this.now()));
    this.retries.add(timer);
  }

  /** Start the next wanted seam that has no work yet, when nothing is rendering. */
  private pump(): void {
    if (this.disposed || this.running) return;
    const next = this.first();
    if (!next) return;
    void this.prepare(next);
  }

  private read(song: StudioSong, index: number | undefined): Promise<Audio | null> {
    const found = index === undefined ? this.deps.songAudio?.(song) : this.deps.audio(index);
    return (found ?? Promise.resolve(null)).catch(() => null); // a song that will not read gives no audio, and prepare says why the seam was skipped
  }

  private async prepare(seam: Wanted): Promise<void> {
    const [from, to] = await Promise.all([this.read(seam.a, seam.fromIndex), this.read(seam.b, seam.toIndex)]);
    // the order may have moved on while the songs were read
    if (this.disposed || this.running || this.jobs.has(seam.key) || !this.wanted.some((one) => one.key === seam.key)) return this.pump();
    if (!from || !to) {
      // noted as done, so the seam after it is prepared rather than this one asked for again
      const none: NoSeam = { status: 'none', reason: 'a song could not be read here', attempts: [], tookMs: 0, implementation: studioImplementation() };
      const job: Job = { key: seam.key, a: seam.a, b: seam.b, levels: null, controller: new AbortController(), result: Promise.resolve(none), done: none };
      this.jobs.set(seam.key, job);
      this.failedAt(job);
      this.tell();
      return this.pump();
    }
    const levels = { a: await this.deps.level(from).catch(() => 1), b: await this.deps.level(to).catch(() => 1) };
    if (this.disposed || this.running || this.jobs.has(seam.key) || !this.wanted.some((one) => one.key === seam.key)) return this.pump();
    // the mix's own came to be wanted while this request's songs were read: it goes first
    if (seam.forRequest && this.first()?.key !== seam.key) return this.pump();
    this.start(seam.key, seam.a, seam.b, { from, to, levels });
  }

  private start(key: string, a: StudioSong, b: StudioSong, songs: { from: Audio; to: Audio; levels: { a: number; b: number } }, enteredUntil?: number | null): Job {
    const controller = new AbortController();
    const job: Job = { key, a, b, levels: songs.levels, controller, result: Promise.resolve(null as never), done: null, enteredUntil };
    job.result = this.make(job, songs).then((outcome) => {
      job.done = outcome;
      job.age = (this.stamp += 1);
      if (outcome.status === 'clip') this.made += 1;
      return outcome;
    });
    this.jobs.set(key, job);
    this.running = job;
    this.tell();
    void job.result.finally(() => {
      if (this.running === job) this.running = null;
      this.tell();
      // an abandoned seam may be asked again at once, a failed one after its backoff (D2)
      if (job.done?.status !== 'clip' && this.jobs.get(key) === job && controller.signal.aborted) this.jobs.delete(key);
      else if (this.jobs.get(key) === job && retryable(job.done, controller.signal.aborted)) this.failedAt(job);
      else if (job.done?.status === 'clip') this.failures.delete(key);
      this.trim();
      this.pump();
    });
    return job;
  }

  /** The seam maker's way to this pair's stems, with the best-ranked options' windows already
   * splitting; null when no stem is split here. */
  private stemsFor(job: Job, songs: { from: Audio; to: Audio }, answer: CandidatesAnswer): MakerStems | null {
    const stems = this.deps.stems;
    if (!stems) return null;
    const songOf = (window: NamedWindow): [StudioSong, Audio] | null => {
      if (window.songId === job.a.songId) return [job.a, songs.from];
      if (window.songId === job.b.songId) return [job.b, songs.to];
      return null;
    };
    const made: MakerStems = {
      cannotSplit: () => stems.cannotSplit(),
      voice: (window, signal) => {
        const found = songOf(window);
        return found ? stems.voice(found[0], found[1], window, signal) : Promise.resolve(null);
      },
    };
    if (!stems.cannotSplit()) {
      const ahead = (answer.options ?? []).slice(0, SPLIT_AHEAD_OPTIONS).find((entry) => namedWindowsInJson(entry.script).length);
      for (const window of ahead ? namedWindowsInJson(ahead.script) : []) void made.voice(window, job.controller.signal);
    }
    return made;
  }

  /** Singing in the stems the player split ahead: A's last stretch, B's first. */
  private async heard(job: Job): Promise<{ a: HeardSpans | null; b: HeardSpans | null } | undefined> {
    const heard = this.deps.stems?.heard;
    if (!heard) return undefined;
    const [a, b] = await Promise.all([
      heard.call(this.deps.stems, job.a, 'tail').catch(() => null), // no singing spans: the move is chosen without them
      heard.call(this.deps.stems, job.b, 'head').catch(() => null), // no singing spans: the move is chosen without them
    ]);
    return { a, b };
  }

  /** The renderer, each finished take timed for this device's render speed (D10). */
  private timed(): MakerRender {
    const speed = this.speed;
    if (!speed) return this.deps.render;
    return async (script, sources, options) => {
      const began = this.now();
      const answer = await this.deps.render(script, sources, options);
      if (answer.status === 'ready' && answer.clip[0]?.length) speed.record(answer.clip[0].length / SAMPLE_RATE, this.now() - began);
      return answer;
    };
  }

  /** One seam: from the device's store when it was made before, else the seam maker's loop. */
  private async make(job: Job, songs: { from: Audio; to: Audio; levels: { a: number; b: number } }): Promise<MadeSeam | NoSeam> {
    const began = this.now();
    const implementation = studioImplementation();
    const none = (reason: string): NoSeam => ({ status: 'none', reason, attempts: [], tookMs: this.now() - began, implementation });
    // background measuring holds off while a transition is in hand (seamWork.ts)
    const done = seamWorkStarted();
    try {
      if (!(await this.deps.measured(job.a, job.b))) return none('a song is not measured here and in the account');
      const answer = await this.candidates(job.a.songId, job.b.songId, job.enteredUntil);
      if (job.controller.signal.aborted) return none('it was no longer wanted');
      if (!answer?.options?.length || !answer.fingerprint) return none('the planner had no transition for these songs');
      job.version = answer.fingerprint;
      const clipKey: ClipKey = { shaA: job.a.sha, shaB: job.b.sha, fingerprint: answer.fingerprint, levels: songs.levels, implementation };
      const stored = await this.deps.store?.get(clipKey).catch(() => null); // a kept clip that will not read is made again
      // a clip kept before that failed its checks is never played again (D2): it is made again
      if (stored && keepable(stored) && !(stored.fellBack && stored.move === 'cut_on_one')) {
        this.log(`[studio] ${job.a.songId} > ${job.b.songId}: kept from before, ${stored.move}${stored.passed ? '' : ' (did not pass every check)'}`);
        this.deps.report?.({ a: job.a.songId, b: job.b.songId }, stored, answer);
        this.keep({ a: job.a.songId, b: job.b.songId }, stored, answer);
        return stored;
      }
      const { options, fallback } = rankedFrom(answer);
      const fingerprint = answer.fingerprint;
      const variety = this.pairVariety.get(`${job.a.songId}>${job.b.songId}`);
      const leaveAfter = this.answerLeave.get(answer);
      const stems = this.stemsFor(job, songs, answer);
      const heard = await this.heard(job);
      const outcome = await makeSeam({
        options,
        fallback,
        maxRepairs: Number.isInteger(answer.max_repairs) ? answer.max_repairs : MAX_REPAIRS,
        a: { songId: job.a.songId, audio: songs.from, level: songs.levels.a },
        b: { songId: job.b.songId, audio: songs.to, level: songs.levels.b },
        render: this.timed(),
        fetchScript: async (index) => {
          const script = leaveAfter === undefined
            ? await this.deps.script(job.a.songId, job.b.songId, index, fingerprint, variety)
            : await this.deps.script(job.a.songId, job.b.songId, index, fingerprint, variety, leaveAfter);
          return script && typeof script === 'object' ? JSON.stringify(script) : null;
        },
        deadline: began + SEAM_BUDGET_MS,
        now: this.now,
        signal: job.controller.signal,
        stems,
        heard,
        // the stretcher the render worker is asked for (renderSpawn.ts): Signalsmith takes a long blend
        ...(flagListed('render.device_stretch') ? { stretch: 'signalsmith' as const } : {}),
      });
      this.log(outcome.status === 'clip'
        ? `[studio] ${job.a.songId} > ${job.b.songId}: ${outcome.move}${outcome.fellBack ? ' (the fallback cut)' : ''}, ${outcome.passed ? 'passed' : outcome.nearMiss ? 'near miss' : 'did not pass'}, ${outcome.attempts.length} tried, ${outcome.tookMs} ms, ${outcome.implementation}`
        : `[studio] ${job.a.songId} > ${job.b.songId}: no clip, ${outcome.reason}, ${outcome.tookMs} ms`);
      if (outcome.status === 'clip') {
        // kept only under the stretcher that made it: a worker that could not load the asked-for
        // stretcher made it with WSOLA, which is not kept as Signalsmith's
        if (keepable(outcome) && outcome.implementation.startsWith(implementation)) void this.deps.store?.put(clipKey, outcome);
        this.deps.report?.({ a: job.a.songId, b: job.b.songId }, outcome, answer);
        this.keep({ a: job.a.songId, b: job.b.songId }, outcome, answer);
      }
      return outcome;
    } catch (problem) {
      return none(problem instanceof Error ? problem.message : String(problem));
    } finally {
      done();
    }
  }
}
