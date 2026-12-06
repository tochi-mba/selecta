import { roundHalfEven } from '../dsp/analysis/numeric';
import type { RenderedClip, SeamSchedule, TrackTiming } from '../dsp/seams';
import { RECENT_MOVES } from '../dsp/seamScript';
import { flagListed } from '../flags';
import { bytesSha256 } from '../media/identity';
import { dataSaverNow } from './dataSaver';
import { playsLite } from './liteProbe';
import type { ResolvedTrack } from '../media/resolve';
import type { Request } from './accountFacts';
import { LATE_GUARD_SECONDS, type AccountSeamAnswer, type AccountSeamAsk } from './accountSeams';
import { RENDER_WAIT_MS, renderedSchedule } from './renderedPlan';
import { planStudios, type ConnectionLike } from './studioPlan';
import { playedKey, type CloudPrepared } from '../views/liveTransitions';

/** Transitions made in the cloud, played by the shared engine (cloud.studio_seams, two-places
 * plan Phase 5; docs/engineering/device-studio-playback.md, "Transitions made in the cloud").
 *
 * For each of the next two seams that studioPlan.ts gives the cloud studio, the seams route is
 * asked (`POST /api/hosted/seams`, catalogue song ids, the planned move, the interactive lane)
 * and asked again with a bounded backoff while it is queued or running. Each answer names both
 * songs' lossless files and, once each song's loudness is known, the level the clip is made at:
 * a song next to a cloud seam plays from that file at that level (`songAt`), so the clip and the
 * song are one decode at one level. Once ready, the clip is fetched, checked against its SHA-256
 * and decoded by the playing context. When the seam is planned, `planned` hands the provider the
 * clip as a rendered seam, waiting at most the device studio's render wait; anything else (not
 * ready in time, refused, the day's allowance used up, no cloud copy) is a reason, and the seam
 * plays live. Nothing from this device is sent: catalogue ids, a move and a lane, and the bytes
 * come down from signed links (cloudLibrary.egress.test.ts).
 *
 * cloud.data_saver (dataSaver.ts): on a phone plan the route is asked with `lite`, and each song
 * and clip with a compressed copy plays from it (hosted_lite.py), when this browser decodes the
 * copies at their sources' sample positions (liteProbe.ts); a file with no copy yet plays
 * lossless. A song plays only next to a clip made from it, from either file. */

export const cloudSeamsOn = (): boolean => flagListed('cloud.studio_seams');
/** planner.mix_variety: each hand-off is asked with the mix so far, as a hosted mix asks
 * (`mixSoFar`, src/selecta/hosted_mix_seams.py). */
export const mixVarietyOn = (): boolean => flagListed('planner.mix_variety');
/** Names a clip made by the cloud studio wherever a transition names what made it. */
export const CLOUD_CLIP_IMPLEMENTATION = 'cloud-studio-1';
/** Said in the seam info for a transition made in the cloud. */
export const CLOUD_TRANSITION_WHY = 'Prepared in your cloud library.';
/** Said in the seam info, once per transition, when the day's allowance is used up. */
export const ALLOWANCE_USED_LINE = 'Today’s prepared transitions are used up; the rest are worked out as the mix plays.';

/** Seams prepared ahead of the playing song, as the device studio's. */
export const SEAMS_AHEAD = 2;
/** The earlier moves an automatic hand-off is asked with (seamScript.ts: one window everywhere). */
export { RECENT_MOVES };
/** Waits between asks while the cloud studio works, then the last again; and the whole bound. */
export const POLL_DELAYS_MS = [2000, 4000, 8000, 15_000, 30_000] as const;
export const POLL_FOR_MS = 15 * 60_000;
/** Failed asks in a row before giving up on a seam. */
export const ERRORS_TRIED = 4;
/** How long a song about to play waits for its seam's first answer, as a first song's level. */
export const LOSSLESS_WAIT_MS = 2500;
/** A signed link is good for 15 minutes; one older than this is asked for again. */
export const LINK_FRESH_MS = 12 * 60_000;
/** A cloud clip can start this long before its first song ends, at the most. */
const EARLIEST_CLIP_S = 75;
const MARGIN_SECONDS = 4;
/** A decoded clip may differ from its stated length by this much. */
const LENGTH_SLACK_S = 0.05;

export type Lane = 'interactive' | 'standard';
/** A file's compressed copy for a phone plan (cloud.data_saver), or null while it is being made. */
export type LiteLink = { url: string; sha256: string };
export type FileLink = { url: string; sha256: string; sample_rate: number; seconds: number; lite?: LiteLink | null };
/** `key_move`: the clip is the key-moved blend (cloud.key_moved_blend, hosted_pairs._key_move):
 * how far B moved, and what that did, in words the seam info shows. Absent or null otherwise. */
export type ClipLink = {
  url: string; sha256: string; a_source_start: number; b_source_end: number; seconds: number; sample_rate: number;
  switch_at: number | null; b_warp: { output: number[]; source: number[] } | null;
  key_move?: { semitones: number; words: string } | null;
  /** What the seam used, as its worker recorded it (`settings.techniques`), when the route says;
   * the mix so far then names its move alone (`settledOf`). */
  techniques?: string[] | null;
  lite?: LiteLink | null;
};

/** What the seam info says of a transition made in the cloud: where it was made and, for the
 * key-moved blend, what it did to the incoming song. */
export function cloudWhy(clip: ClipLink): string {
  const words = typeof clip.key_move?.words === 'string' ? clip.key_move.words.trim() : '';
  if (!words) return CLOUD_TRANSITION_WHY;
  return `${CLOUD_TRANSITION_WHY} ${words[0].toUpperCase()}${words.slice(1)}${/[.!?]$/.test(words) ? '' : '.'}`;
}
type Levels = { a_gain_db: number; b_gain_db: number };
/** `POST /api/hosted/seams`, as far as the player reads it. */
export type SeamAnswer = {
  state: 'ready' | 'queued' | 'running' | 'waiting_for_analysis' | 'failed' | 'refused';
  why?: string | null; code?: string | null; move?: string | null; passed?: boolean | null; fell_back?: boolean | null;
  files?: { a: FileLink | null; b: FileLink | null } | null;
  clip?: ClipLink | null;
  levels?: Levels | null;
};
type Ready = SeamAnswer & { clip: ClipLink; levels: Levels; files: { a: FileLink; b: FileLink } };

/** One transition asked of the cloud studio: catalogue song ids and the planned move, and the
 * second of the mix it plays at (`at`), counted from the songs' own lengths as if each played
 * whole, as a hosted mix counts it, so it is known before any seam is made. */
export type CloudPair = { a: number; b: number; move: string | null; shape?: string | null; at?: number };
/** One job per hand-off. With planner.mix_variety the second of the mix is part of the seam asked
 * for, so it is part of the job too: the same pair twice in a mix is two hand-offs, and a song
 * whose length comes in later moves every hand-off after it (T-20261204-5237). */
export const pairKey = (pair: CloudPair, variety = mixVarietyOn()): string => `${pair.a}>${pair.b}|${pair.move ?? ''}${pair.shape ? `|${pair.shape}` : ''}${variety && pair.at !== undefined ? `@${roundHalfEven(pair.at)}` : ''}`;

/** The clip's bytes with the answer they belong to and the hash of the file they are (its
 * compressed copy's, with cloud.data_saver), or why there is none. */
export type Asked = { ready: Ready; bytes: ArrayBuffer; sha256: string } | { declined: string };
type Decoded = { length?: number; duration: number; sampleRate: number; numberOfChannels: number; getChannelData(channel: number): Float32Array };

export type AskDeps = {
  request: Request;
  fetchBytes?: (url: string) => Promise<ArrayBuffer>;
  sha256?: (bytes: ArrayBuffer) => Promise<string>;
  sleep?: (ms: number) => Promise<void>;
  now?: () => number;
  /** cloud.data_saver: ask for compressed copies and play them where there are any. */
  lite?: () => boolean;
};

/** The linear gain of a level in dB: one expression for the clip and its songs, so they match. */
export const gainOf = (db: number): number => 10 ** (db / 20);

const plainFetch = async (url: string): Promise<ArrayBuffer> => {
  const response = await fetch(url);
  if (!response.ok) throw Object.assign(new Error('SelectaDJ could not fetch this from your cloud library.'), { status: response.status });
  return response.arrayBuffer();
};
const nap = (ms: number) => new Promise<void>((done) => setTimeout(done, ms));
const within = <T>(work: Promise<T>, ms: number): Promise<T | null> => Promise.race([work, nap(Math.max(0, ms)).then(() => null)]);
const statusOf = (problem: unknown) => Number((problem as { status?: unknown } | null)?.status);
const isReady = (answer: SeamAnswer): answer is Ready => answer.state === 'ready' && !!answer.clip && !!answer.levels && !!answer.files?.a && !!answer.files?.b;

/** One earlier transition as the technique ledger keeps it (`techniques.played`): its move, the
 * techniques its seam used and the whole second of the mix it played at. */
export type PlayedSeam = { move: string; techniques: string[]; at: number | null };
/** The mix around a hand-off (`hosted_context.seam_context`): the moves before it, for an
 * automatic hand-off; with planner.mix_variety the transitions so far (`played`) and the second of
 * the mix this one plays at (`at`); and where the seam into song `a` hands over (`leave_after`,
 * C1). It is part of the seam's key: the same mix asks for the same seam. */
export type MixVariety = { used_moves?: Record<string, number>; recent_moves?: string[]; played?: PlayedSeam[]; at?: number; leave_after?: number };

/** One ask of the route; it throws as the account's API throws. */
export function askOnce(deps: AskDeps, pair: CloudPair, lane: Lane, variety?: MixVariety): Promise<SeamAnswer> {
  const payload: Record<string, unknown> = { a: pair.a, b: pair.b, move: pair.move, lane };
  if (pair.move === 'stem_studio' && pair.shape) {
    payload.shape = pair.shape;
  }
  if (pair.move === null && variety?.used_moves && Object.keys(variety.used_moves).length > 0) {
    payload.used_moves = variety.used_moves;
  }
  if (pair.move === null && variety?.recent_moves && variety.recent_moves.length > 0) {
    payload.recent_moves = variety.recent_moves.slice(-RECENT_MOVES);
  }
  if (variety?.played && variety.played.length > 0) {
    payload.played = variety.played.slice(-RECENT_MOVES);
    if (variety.at !== undefined) payload.at = variety.at;
  }
  if (variety?.leave_after !== undefined) payload.leave_after = variety.leave_after;
  if (deps.lite?.()) payload.lite = true;
  return deps.request<SeamAnswer>('/hosted/seams', {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

/** C1, as a hosted mix asks (`hosted_context.ask`): a hand-off is asked for without
 * `leave_after`, and only when its clip starts inside the seam before (`a_source_start` before
 * that seam's `b_source_end`, `end`) is it asked again with `leave_after` set to that end.
 * `asked` hears the context it is then asked with. */
export type LeaveRule = { end: () => Promise<number | null>; asked?: (variety: MixVariety) => void };

/** Ask for one pair until its clip is ready, refused or failed, or POLL_FOR_MS has passed.
 * `told` hears every answer, for the lossless files and levels it carries; `leave` is the seam
 * before's end, for C1. With `answerOnly` it stops once a ready answer is in (after C1) and
 * fetches no clip: its bytes are empty. */
export async function askPair(pair: CloudPair, lane: Lane, deps: AskDeps, signal: AbortSignal, told?: (answer: SeamAnswer) => void, variety?: MixVariety, leave?: LeaveRule, answerOnly = false): Promise<Asked> {
  const now = deps.now ?? Date.now;
  const sleep = deps.sleep ?? nap;
  const began = now();
  let errors = 0;
  let asking = variety;
  for (let step = 0; !signal.aborted; step += 1) {
    try {
      const answer = await askOnce(deps, pair, lane, asking);
      errors = 0;
      if (signal.aborted) break;
      told?.(answer);
      if (isReady(answer) && leave && asking?.leave_after === undefined) {
        const end = await leave.end();
        if (signal.aborted) break;
        if (end !== null && answer.clip.a_source_start < end) {
          // it starts inside the seam before: asked again at once from that seam's end
          asking = { ...asking, leave_after: end };
          leave.asked?.(asking);
          continue;
        }
      }
      if (isReady(answer) && answerOnly) return { ready: answer, bytes: new ArrayBuffer(0), sha256: '' };
      if (isReady(answer)) {
        const file = (deps.lite?.() ? answer.clip.lite : null) ?? answer.clip;
        const bytes = await (deps.fetchBytes ?? plainFetch)(file.url);
        if (await (deps.sha256 ?? bytesSha256)(bytes) !== file.sha256) return { declined: 'the transition from your cloud library did not arrive whole' };
        return { ready: answer, bytes, sha256: file.sha256 };
      }
      if (answer.state === 'ready') return { declined: 'the transition from your cloud library came without a song’s file' };
      if (answer.state === 'refused') return { declined: answer.code === 'allowance_used' ? ALLOWANCE_USED_LINE : `the cloud library could not take it on: ${answer.why ?? 'it was busy'}` };
      if (answer.state === 'failed') return { declined: `the cloud library could not make it: ${answer.why ?? 'it stopped part way'}` };
    } catch (problem) {
      const status = statusOf(problem);
      if (status === 404) return { declined: 'a song is not in your cloud library' };
      if (status === 400 || status === 403) return { declined: 'the cloud library does not make this transition' };
      errors += 1;
      if (errors >= ERRORS_TRIED) return { declined: 'your cloud library could not be reached' };
    }
    const delay = POLL_DELAYS_MS[Math.min(step, POLL_DELAYS_MS.length - 1)];
    if (now() - began + delay > POLL_FOR_MS) return { declined: 'the transition from your cloud library took too long' };
    await sleep(delay);
  }
  return { declined: 'it was no longer wanted' };
}

/** A hand-off whose answer is in (ready, failed or refused), as the mix so far counts it
 * (`hosted_mix_seams.seams_of`): a ready clip's move, the techniques it used and where B takes
 * over (`b_source_end`, for C1); a hand-off that plays straight counts nothing. */
export type SettledSeam = { move: string | null; techniques: string[]; end: number | null };
export const STRAIGHT: SettledSeam = { move: null, techniques: [], end: null };

/** The answer's count in the mix so far, or null while it is not in (queued, running, waiting). */
export function settledOf(answer: SeamAnswer | null | undefined, pair: CloudPair): SettledSeam | null {
  if (!answer) return null;
  if (answer.state === 'ready' && answer.clip) {
    const move = answer.move || pair.move || null;
    const named = answer.clip.techniques;
    const techniques = Array.isArray(named) && named.length > 0 && named.every((name) => typeof name === 'string') ? named.slice(0, 16) : move ? [move] : [];
    const end = Number.isFinite(answer.clip.b_source_end) ? answer.clip.b_source_end : null;
    return { move, techniques, end };
  }
  return ['ready', 'failed', 'refused'].includes(answer.state) ? STRAIGHT : null;
}

/** The moves before the hand-off leaving `index`, newest last, for an automatic one: each
 * earlier cloud seam's move as `chosen` names it, else as planned (planner.mix_variety off). */
export function earlierMoves(index: number, pairs: readonly (CloudPair | null)[], chosen: (index: number) => string | null | undefined): MixVariety | undefined {
  if (pairs[index]?.move !== null) return undefined;
  const used: Record<string, number> = {};
  const recent: string[] = [];
  for (let at = 0; at < index; at += 1) {
    const move = chosen(at) ?? pairs[at]?.move ?? null;
    if (!pairs[at] || !move || move === 'auto') continue;
    used[move] = (used[move] ?? 0) + 1;
    recent.push(move);
  }
  return recent.length > 0 ? { used_moves: used, recent_moves: recent.slice(-RECENT_MOVES) } : undefined;
}

/** planner.mix_variety: the mix so far before the hand-off leaving `index`, from the answers in
 * (`settled`, by position), as `hosted_mix_seams.seams_of` builds it: only hand-offs that made a
 * clip count, each with its techniques and its whole second of the mix, and this one's second.
 * A seam that is not the cloud's (null) counts nothing. */
export function mixSoFar(index: number, pairs: readonly (CloudPair | null)[], settled: readonly (SettledSeam | null | undefined)[]): MixVariety | undefined {
  const used: Record<string, number> = {};
  const recent: string[] = [];
  const played: PlayedSeam[] = [];
  for (let at = 0; at < index; at += 1) {
    const seam = pairs[at] ? settled[at] : null;
    if (!seam?.move) continue;
    used[seam.move] = (used[seam.move] ?? 0) + 1;
    recent.push(seam.move);
    const second = pairs[at]?.at;
    played.push({ move: seam.move, techniques: [...seam.techniques], at: second === undefined ? null : roundHalfEven(second) });
  }
  const context: MixVariety = {};
  if (pairs[index]?.move === null && recent.length > 0) Object.assign(context, { used_moves: used, recent_moves: recent.slice(-RECENT_MOVES) });
  if (played.length > 0) {
    context.played = played.slice(-RECENT_MOVES);
    const second = pairs[index]?.at;
    if (second !== undefined) context.at = roundHalfEven(second);
  }
  return Object.keys(context).length > 0 ? context : undefined;
}

/** The clip as the scheduler plays it, from its decode at the playing context's rate: A's start
 * and B's end are counted in samples at that rate (the songs decode at it too, whatever rate their
 * files carry). Null when the decode is not the clip the answer describes. */
export function clipFrom(audio: Decoded, ready: Ready): RenderedClip | null {
  const rate = audio.sampleRate;
  const { clip, levels } = ready;
  if (!(rate > 0) || audio.numberOfChannels < 1 || Math.abs(audio.duration - clip.seconds) > LENGTH_SLACK_S) return null;
  const channels = Array.from({ length: Math.min(2, audio.numberOfChannels) }, (_, channel) => audio.getChannelData(channel));
  const seconds = channels[0].length / rate;
  return {
    channels,
    sampleRate: rate,
    aStartSample: roundHalfEven(clip.a_source_start * rate),
    bEndSample: roundHalfEven(clip.b_source_end * rate),
    levels: { a: gainOf(levels.a_gain_db), b: gainOf(levels.b_gain_db) },
    // an older seam says neither: "now playing" moves at the clip's middle, and B runs straight
    switchAt: clip.switch_at ?? seconds / 2,
    bWarp: clip.b_warp ?? { output: [0, seconds], source: [clip.b_source_end - seconds, clip.b_source_end] },
    implementation: CLOUD_CLIP_IMPLEMENTATION,
  };
}

/** How long the provider may wait for a clip still being made: at most the render wait, and
 * never past the earliest a clip could start, less the live plan's guard. */
export function cloudWaitMs(ask: Pick<AccountSeamAsk, 'fromIndex' | 'fromSeconds'>, heard: { index: number; seconds: number } | null): number {
  const at = heard && heard.index === ask.fromIndex ? heard.seconds : 0;
  const room = ask.fromSeconds - EARLIEST_CLIP_S - at - LATE_GUARD_SECONDS - MARGIN_SECONDS;
  return Math.max(0, Math.min(RENDER_WAIT_MS, room * 1000));
}

const bare = (durationSeconds: number): TrackTiming => ({ beats: [], tempo: { bpm: 0, confidence: 0, ambiguous: true }, durationSeconds });

/** A song's lossless file as the engine loads it: its own id (the file's hash, so the decode cache
 * never mixes it up with the song's original) and the level it plays at. */
export type CloudTrack = { id: string; source: 'hosted'; level: number; data: () => Promise<ArrayBuffer> };

type Made = { audio: Decoded; ready: Ready } | { declined: string };
type Job = {
  key: string; pair: CloudPair; control: AbortController;
  latest: SeamAnswer | null; answeredAt: number;
  answered: Promise<void>; outcome: Promise<Made>; done: Made | null;
  /** The mix context it is asked with, so a link signed again names the same seam. */
  variety: MixVariety | undefined;
  /** Done once its answer is in (or it is no longer asked for), for the hand-offs after it. */
  settled: Promise<void>;
};

export type CloudSeamsDeps = AskDeps & {
  /** Decode bytes as the speaker decodes them, at its context's rate; null when it cannot. */
  decode(bytes: ArrayBuffer): Promise<Decoded | null>;
  /** Which mix position plays and how far into it, or null. */
  heard?(): { index: number; seconds: number } | null;
  /** Whether the flag is on now. */
  on?(): boolean;
  /** Whether this browser decodes the compressed copies at their sources' sample positions
   * (liteProbe.ts, on `decode`). */
  canPlayLite?(): Promise<boolean>;
};

export class CloudSeams {
  private seams: readonly (CloudPair | null)[] = [];
  private followed = false;
  /** cloud.live_merge: the order changed and the new mix's seams have not been followed yet. */
  private remixing = false;
  private wake: () => void = () => undefined;
  private firstFollow = new Promise<void>((done) => { this.wake = done; });
  private readonly jobs = new Map<string, Job>();
  /** Each decoded song's file, so a clip plays only between the files it was made from. */
  private readonly files = new WeakMap<object, string>();
  private readonly fallen = new Set<string>();
  /** Moves chosen for earlier seams in this mix (by seam index), so auto seams rotate creatively. */
  private readonly chosenMoves = new Map<number, string>();
  /** Each hand-off's answer once in, by the position it leaves, with the seam it answers: the mix
   * so far (planner.mix_variety) and the seam before's end (C1) are read from these. */
  private readonly answersIn = new Map<number, { key: string; seam: SettledSeam }>();
  /** planner.mix_variety: the hand-offs before the next two asked for their answers alone (by
   * position and key), and what stops those asks when the mix changes or the player goes. */
  private readonly earlier = new Map<string, Promise<void>>();
  private earlierControl = new AbortController();
  /** Bounded LRU of recently decoded transition clips (by clip sha256) so skip-back/replay is 0ms. */
  private readonly decodedCache = new Map<string, Decoded>();
  private disposed = false;
  private readonly now: () => number;
  private readonly listeners = new Set<() => void>();
  private shown: Readonly<Record<string, CloudPrepared>> = {};
  /** cloud.data_saver: whether this browser plays the copies, once checked (liteProbe.ts). */
  private liteChecked: Promise<boolean> | null = null;
  private litePlays = false;
  /** The route's deps, asking for copies while they are wanted and this browser plays them. */
  private readonly asking: CloudSeamsDeps;

  constructor(private readonly deps: CloudSeamsDeps) {
    this.now = deps.now ?? Date.now;
    this.asking = { ...deps, lite: () => this.litePlays && this.liteWanted() };
  }

  private liteWanted(): boolean {
    return (this.deps.lite ?? dataSaverNow)();
  }

  /** Whether songs and clips play from their copies now: wanted, and this browser plays them
   * (checked once, the first time they are wanted). */
  private async lite(): Promise<boolean> {
    if (!this.liteWanted()) return false;
    this.liteChecked ??= (this.deps.canPlayLite ?? (() => playsLite(this.deps.decode)))()
      .catch(() => false)
      .then((plays) => (this.litePlays = plays));
    return this.liteChecked;
  }

  private on(): boolean {
    return !this.disposed && (this.deps.on?.() ?? cloudSeamsOn());
  }

  /** Told whenever an upcoming transition's state changes (`prepared`). */
  onChange(listen: () => void): () => void {
    this.listeners.add(listen);
    return () => { this.listeners.delete(listen); };
  }

  /** The upcoming transitions the cloud studio is making or has made, by `playedKey`, so Up
   * next can say so. Until 2026-11-30 the card said "Worked out in your browser" while a
   * finished clip from the cloud library was waiting to play. Stable between changes. */
  prepared(): Readonly<Record<string, CloudPrepared>> {
    return this.shown;
  }

  private changed(): void {
    const next: Record<string, CloudPrepared> = {};
    for (const job of this.jobs.values()) {
      const state = job.done
        ? ('audio' in job.done ? 'ready' : null)
        : job.latest && ['failed', 'refused'].includes(job.latest.state) ? null : 'working';
      if (state) next[playedKey(job.pair.a, job.pair.b)] = state;
    }
    const same = Object.keys(next).length === Object.keys(this.shown).length
      && Object.entries(next).every(([key, value]) => this.shown[key] === value);
    if (same) return;
    this.shown = next;
    for (const listen of this.listeners) listen();
  }

  /** cloud.live_merge: the mix's order changed while it plays, so the seams held by position no
   * longer name the right songs. Until the new mix's seams are followed, a song or a seam asked
   * for waits for them (as for the first follow, at most LOSSLESS_WAIT_MS), and no seam is
   * looked up at a position that now holds other songs. */
  mixChanged(): void {
    if (this.disposed || !this.followed) return;
    this.followed = false;
    this.remixing = true;
    this.answersIn.clear();
    this.earlierControl.abort();
    this.earlierControl = new AbortController();
    this.earlier.clear();
    this.firstFollow = new Promise<void>((done) => { this.wake = done; });
  }

  /** The mix's cloud seams, by the position of the song each leaves (null where a seam is not the
   * cloud's), and the position playing: the next two are asked for, any other is dropped. */
  follow(seams: readonly (CloudPair | null)[], position: number): void {
    if (this.disposed) return;
    this.seams = [...seams];
    this.followed = true;
    this.remixing = false;
    this.wake();
    const wanted = new Set<string>();
    for (let step = 0; step < SEAMS_AHEAD && this.on(); step += 1) {
      const pair = seams[position + step];
      if (pair) wanted.add(pairKey(pair));
    }
    // a seam no longer among the next two (it played, or the mix was edited) is dropped
    for (const [key, job] of this.jobs) {
      if (wanted.has(key)) continue;
      job.control.abort();
      this.jobs.delete(key);
    }
    for (let step = 0; step < SEAMS_AHEAD; step += 1) this.ensure(position + step);
    this.changed();
  }

  /** The answer of the hand-off leaving `at`, once in, while that position still holds it. */
  private answerAt(at: number): SettledSeam | null {
    const kept = this.answersIn.get(at);
    const pair = this.seams[at];
    return kept && pair && kept.key === pairKey(pair) ? kept.seam : null;
  }

  /** Wait for the answer of the hand-off leaving `at` while this player still asks for it. */
  private async inTurn(at: number, self: Job | null): Promise<void> {
    const pair = this.seams[at];
    const job = pair ? this.jobs.get(pairKey(pair)) : undefined;
    if (job && job !== self && !this.answerAt(at)) await job.settled;
  }

  /** What a hand-off is asked with. With planner.mix_variety it waits its turn (every earlier
   * hand-off answers first) and names the mix so far from the answers in (`mixSoFar`), as the
   * export and a hosted mix do, so all three ask for one seam. An earlier hand-off this player
   * has no answer for (the mix started after it, or it played before its answer came) is asked
   * for its answer alone (`settleEarlier`), so it counts as the export counts it
   * (T-20261204-5237). Without it, an automatic hand-off names the earlier moves chosen or
   * planned, as before. */
  private async contextFor(index: number, self: Job | null): Promise<MixVariety | undefined> {
    if (!mixVarietyOn()) return earlierMoves(index, this.seams, (at) => this.chosenMoves.get(at));
    for (let at = 0; at < index; at += 1) {
      await this.inTurn(at, self);
      if (!this.answerAt(at)) await this.settleEarlier(at);
    }
    return mixSoFar(index, this.seams, this.seams.map((_, at) => this.answerAt(at)));
  }

  /** planner.mix_variety: the answer of an earlier hand-off this player is not asking for, asked
   * on the standard lane with its own mix so far, as the export asks it; no clip is fetched or
   * decoded. Once per position and seam until the mix changes. */
  private settleEarlier(at: number): Promise<void> {
    const pair = this.seams[at];
    if (!pair || this.disposed) return Promise.resolve();
    const key = pairKey(pair);
    const named = `${at}|${key}`;
    const had = this.earlier.get(named);
    if (had) return had;
    const { signal } = this.earlierControl;
    let latest: SeamAnswer | null = null;
    const work = this.contextFor(at, null)
      .then((variety) => askPair(pair, 'standard', this.asking, signal, (answer) => { latest = answer; }, variety, { end: () => this.endBefore(at, null) }, true))
      .then(() => undefined, () => undefined)
      .finally(() => {
        const seam = settledOf(latest, pair);
        const still = this.seams[at];
        if (seam && !signal.aborted && still && pairKey(still) === key) this.answersIn.set(at, { key, seam });
      });
    this.earlier.set(named, work);
    return work;
  }

  /** Where B takes over in the seam into song `index`, once its answer is in, for C1; null when
   * that seam is not the cloud's or made no clip. */
  private async endBefore(index: number, self: Job | null): Promise<number | null> {
    await this.inTurn(index - 1, self);
    return this.answerAt(index - 1)?.end ?? null;
  }

  /** The job for the seam leaving `index`, started when it has none. */
  private ensure(index: number): Job | null {
    const pair = this.seams[index];
    if (!pair || !this.on()) return null;
    const key = pairKey(pair);
    const had = this.jobs.get(key);
    if (had) return had;
    const control = new AbortController();
    let heard = () => undefined as void;
    let settle = () => undefined as void;
    const job: Job = {
      key, pair, control, latest: null, answeredAt: 0, answered: new Promise<void>((done) => { heard = done; }),
      outcome: Promise.resolve({ declined: '' }), done: null, variety: undefined, settled: new Promise<void>((done) => { settle = done; }),
    };
    // a seam no longer wanted holds up none after it
    control.signal.addEventListener('abort', () => settle(), { once: true });
    const told = (answer: SeamAnswer) => {
      job.latest = answer;
      job.answeredAt = this.now();
      if (answer.move) this.chosenMoves.set(index, answer.move);
      heard();
      this.changed();
    };
    const leave: LeaveRule = { end: () => this.endBefore(index, job), asked: (variety) => { job.variety = variety; } };
    job.outcome = this.contextFor(index, job).then(async (variety) => {
      job.variety = variety;
      await this.lite();
      return askPair(pair, 'interactive', this.asking, control.signal, told, variety, leave);
    }).finally(() => {
      const seam = settledOf(job.latest, pair);
      if (seam) this.answersIn.set(index, { key, seam });
      settle();
    }).then(async (asked): Promise<Made> => {
      if ('declined' in asked) return asked;
      const sha = asked.sha256;
      const cached = this.decodedCache.get(sha);
      if (cached) {
        this.decodedCache.delete(sha);
        this.decodedCache.set(sha, cached);
        return { audio: cached, ready: asked.ready };
      }
      const audio = await this.deps.decode(asked.bytes).catch(() => null); // a clip that will not decode is declined below with its reason
      if (audio) {
        this.decodedCache.set(sha, audio);
        if (this.decodedCache.size > 6) {
          const oldest = this.decodedCache.keys().next().value;
          if (oldest !== undefined) this.decodedCache.delete(oldest);
        }
      }
      return audio ? { audio, ready: asked.ready } : { declined: 'the transition from your cloud library could not be read here' };
    }).then((made) => {
      job.done = made;
      heard();
      this.changed();
      return made;
    });
    this.jobs.set(key, job);
    return job;
  }

  /** The song at a mix position from its lossless file, at the level its clip is made at, or
   * null: it then plays from wherever it would have. `original` reads it the usual way, used
   * when the lossless file cannot be had after all. */
  async songAt(index: number, songId: number, original: () => Promise<ResolvedTrack | null>, waitMs = LOSSLESS_WAIT_MS): Promise<CloudTrack | null> {
    if (!this.on()) return null;
    const began = this.now();
    if (!this.followed) await within(this.firstFollow, waitMs);
    const into = this.seams[index - 1];
    const out = this.seams[index];
    const sides: { job: Job; side: 'a' | 'b' }[] = [];
    if (into && into.b === songId) {
      const job = this.jobs.get(pairKey(into));
      if (job) sides.push({ job, side: 'b' });
    }
    if (out && out.a === songId) {
      // the seam out of a song about to play is wanted anyway: a start can come before the
      // position playing is known
      const job = this.ensure(index);
      if (job) sides.push({ job, side: 'a' });
    }
    if (!sides.length) return null;
    const usable = () => sides.find(({ job, side }) => {
      const answer = job.latest;
      return answer && ['ready', 'queued', 'running'].includes(answer.state) && answer.files?.[side] && answer.levels;
    });
    if (!usable()) await within(Promise.race(sides.map(({ job }) => job.answered)), waitMs - (this.now() - began));
    if (!usable()) await within(Promise.all(sides.map(({ job }) => job.answered)), waitMs - (this.now() - began));
    const found = usable();
    return found ? this.track(found.job, found.side, original, await this.lite()) : null;
  }

  private track(job: Job, side: 'a' | 'b', original: () => Promise<ResolvedTrack | null>, lite: boolean): CloudTrack {
    const answer = job.latest!;
    const lossless = answer.files![side]!;
    // cloud.data_saver: its compressed copy when it has one, else its lossless file
    const copy = lite ? lossless.lite ?? null : null;
    const file = copy ?? lossless;
    const urlOf = (asked: SeamAnswer | null | undefined) => (copy ? asked?.files?.[side]?.lite?.url : asked?.files?.[side]?.url);
    const db = side === 'a' ? answer.levels!.a_gain_db : answer.levels!.b_gain_db;
    const id = `cloud:${file.sha256}`;
    const fetchBytes = this.deps.fetchBytes ?? plainFetch;
    const link = async (again: boolean): Promise<string> => {
      if (!again && this.now() - job.answeredAt < LINK_FRESH_MS) return urlOf(job.latest) ?? file.url;
      // signed again (a long pause, a seek, a song that starts after its link ran out)
      const fresh = await askOnce(this.asking, job.pair, 'interactive', job.variety);
      job.latest = fresh;
      job.answeredAt = this.now();
      return urlOf(fresh) ?? file.url;
    };
    return {
      id,
      source: 'hosted',
      level: gainOf(db),
      data: async () => {
        try {
          let bytes: ArrayBuffer;
          try {
            bytes = await fetchBytes(await link(false));
          } catch (problem) {
            if (![400, 401, 403].includes(statusOf(problem))) throw problem;
            bytes = await fetchBytes(await link(true));
          }
          if (await (this.deps.sha256 ?? bytesSha256)(bytes) !== file.sha256) throw new Error('not the file the clip was made from');
          this.fallen.delete(id);
          return bytes;
        } catch (problem) {
          // the song still plays, from its usual file, and no cloud clip plays next to it
          const usual = await original();
          if (!usual) throw problem;
          this.fallen.add(id);
          return usual.data();
        }
      },
    };
  }

  /** The engine decoded the song with this track id; told for every song it plays. */
  noteDecoded(id: number | string, audio: object): void {
    if (typeof id !== 'string' || !id.startsWith('cloud:')) return;
    if (this.fallen.has(id)) this.files.delete(audio);
    else this.files.set(audio, id.slice('cloud:'.length));
  }

  /** The seam provider's hook (dsp/seamProvider.ts `planned`): the cloud's clip for this seam as a
   * rendered seam, why there is none, or null when the seam is not the cloud's. */
  async planned(ask: AccountSeamAsk): Promise<AccountSeamAnswer> {
    if (!this.on() || ask.toIndex !== ask.fromIndex + 1) return null;
    // the mix changed under the music (cloud.live_merge): its seams first, then this one
    if (this.remixing && !(await within(this.firstFollow, LOSSLESS_WAIT_MS).then(() => !this.remixing))) return null;
    const job = this.ensure(ask.fromIndex);
    if (!job) return null;
    const made = job.done ?? await within(job.outcome, cloudWaitMs(ask, this.deps.heard?.() ?? null));
    // a clip that comes later is dropped: this seam plays live
    if (!made) return { declined: 'the transition from your cloud library was not ready in time' };
    if ('declined' in made) return { declined: made.declined };
    const { ready, audio } = made;
    // each song from its lossless file or its compressed copy (cloud.data_saver): both are made
    // from the same source, at the same sample positions
    const madeFrom = (file: FileLink, sha: string | undefined) => sha !== undefined && (sha === file.sha256 || sha === file.lite?.sha256);
    if (!ask.from || !ask.to || !madeFrom(ready.files.a, this.files.get(ask.from)) || !madeFrom(ready.files.b, this.files.get(ask.to))) {
      return { declined: 'a song is not playing from its file in your cloud library' };
    }
    const clip = clipFrom(audio, ready);
    if (!clip) return { declined: 'the transition from your cloud library is not the length it should be' };
    const heard = this.deps.heard?.() ?? null;
    if (heard && heard.index === ask.fromIndex && clip.aStartSample / clip.sampleRate - heard.seconds < LATE_GUARD_SECONDS) {
      return { declined: 'the transition from your cloud library was ready too late' };
    }
    const schedule: SeamSchedule = renderedSchedule(clip, {
      beatsAligned: true,
      move: ready.move ?? 'blend',
      why: cloudWhy(ready.clip),
      chosenBy: { by: 'cloud' },
      studio: { move: ready.move ?? 'blend', passed: ready.passed === true, nearMiss: false, fellBack: ready.fell_back === true, tookMs: 0, implementation: CLOUD_CLIP_IMPLEMENTATION, attempts: [] },
    });
    return { scripted: { a: bare(ask.fromSeconds), b: bare(ask.toSeconds), abilities: ask.abilities, allowed: ask.allowed }, schedule };
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    for (const job of this.jobs.values()) job.control.abort();
    this.earlierControl.abort();
    this.jobs.clear();
    this.wake();
  }
}

/** A mix song as the plan reads it: its length in seconds, when known, and the seam settings of
 * the transition into it. */
export type MixSong = { song_id: number; duration?: number | null; seam?: { settings?: { move?: string | null; shape?: string | null; exit_bar?: number | null; entry_bar?: number | null } | null } | null };

/** The planned move a seam asks the cloud for: a named move, or none for SelectaDJ to choose. */
const moveOf = (song: MixSong): string | null => {
  const move = song.seam?.settings?.move;
  return move && move !== 'auto' ? move : null;
};

/** The cloud's seams of a mix by the position each leaves, null where studioPlan.ts gives a seam
 * to another studio. `ownCopies` names the songs with their own cloud copy (never a version's). */
export async function cloudPairsOf(mix: readonly MixSong[], ownCopies: (songIds: readonly number[]) => Promise<ReadonlySet<number>>, options: { device: boolean; here?: (index: number) => boolean; connection?: ConnectionLike }): Promise<(CloudPair | null)[]> {
  const copies = await ownCopies(mix.map((song) => song.song_id)).catch(() => new Set<number>());
  const plan = planStudios(mix.map((song, index) => ({
    songId: song.song_id,
    cloud: copies.has(song.song_id),
    here: options.here?.(index) ?? false,
    cued: song.seam?.settings?.exit_bar != null || song.seam?.settings?.entry_bar != null,
  })), { cloud: true, device: options.device, connection: options.connection });
  // where each song would end if it played whole: the second of the mix its hand-off is at
  let second = 0;
  const ends = mix.map((song) => (second += Number.isFinite(song.duration) && (song.duration ?? 0) > 0 ? song.duration! : 0));
  return plan.seams.map((studio, index) => {
    if (studio !== 'cloud') return null;
    const move = moveOf(mix[index + 1]);
    const shape = move === 'stem_studio' ? (mix[index + 1].seam?.settings?.shape ?? null) : null;
    const at = ends[index];
    return shape ? { a: mix[index].song_id, b: mix[index + 1].song_id, move, shape, at } : { a: mix[index].song_id, b: mix[index + 1].song_id, move, at };
  });
}

type Planner = (ask: AccountSeamAsk) => Promise<AccountSeamAnswer>;

/** The cloud studio first for its own seams, then the account's planner as before. When the cloud
 * gave no clip, its reason goes on the record (the day's allowance line shows in the seam info). */
export function withCloudSeams(cloud: CloudSeams, other: Planner): Planner {
  return async (ask) => {
    const mine = await cloud.planned(ask).catch(() => null); // a cloud plan that fails hands the pair to the other planner
    if (mine && 'schedule' in mine) return mine;
    const theirs = await other(ask);
    if (!mine || !('declined' in mine)) return theirs;
    if (theirs && 'schedule' in theirs) return { ...theirs, schedule: { ...theirs.schedule, chosenBy: { by: theirs.schedule.chosenBy?.by ?? 'account', note: mine.declined } } };
    // the songs' measured timing still serves this device's own choice (D8)
    return theirs && 'measured' in theirs && theirs.measured ? { declined: mine.declined, measured: theirs.measured } : mine;
  };
}
