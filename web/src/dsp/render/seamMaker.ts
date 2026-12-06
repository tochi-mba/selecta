/** The device studio's loop for one transition (cloud.device_render, ADR-0479): the Desktop's
 * `planner/choose.py choose_transition` over the account planner's ranked options, with the second
 * take of `seam_making.tighten_beats` and the near-miss rule of `seams._best_move`, rendering and
 * auditing each take in the render worker (docs/engineering/device-studio-playback.md).
 *
 * - `repair.nextStep` says which option to try; each take is rendered and audited, its facts fed
 *   back; ACCEPT plays it, FALLBACK ends on the planner's fallback cut, itself rendered and checked.
 * - A take whose beats missed by a steady amount gets one second take with B moved by the measured
 *   gap (`takeStep` TIGHTEN, then KEEP the closer); only the kept take is counted, as on Desktop.
 * - An option this device cannot render (a stem it cannot split, more than a minute of song
 *   stretched by WSOLA, a move that needs word timing, a plan naming other songs, a plan that never
 *   came) is stepped over as the rule steps over a recipe that built no script: not rendered, not
 *   counted.
 * - A script that names stem windows (a mashup's voice, vocals out) has them split on this device
 *   first (dsp/stems/named.ts): the voice from the splitter, the band as the song's own window minus
 *   that voice. Its audit hears who sings from those voices; any other script's audit hears it from
 *   the stems the player split ahead, where they cover what the overlap plays (`spansFor`).
 * - A near miss (`goodEnough`, never a cut) is held, and plays only when the fallback does not pass.
 * - Everything is bounded by `deadline`; past it, or when abandoned, there is no clip.
 *
 * Every take is rendered at the level each song really plays at here (engine/level.ts on the same
 * decode), not the account's loudness number, so the clip's edges meet the native songs level.
 * Pure apart from the injected renderer and script fetch, so it is tested with doubles.
 */

import type { RenderedClip } from '../seams';
import { resample } from '../analysis/resample';
import { STRETCH_MAX_WINDOW_SECONDS } from '../stretchLimits';
import type { RenderSeamResponse, RenderSeamSource } from '../workers/renderWorker';
import { bandSlice, NAMED_STEMS, namedWindow, namedWindows, voiceSpans, windowKey, type NamedWindow, type Voice } from '../stems/named';
import type { Span } from '../stemMoves/voice';
import type { VocalSpans } from './audit';
import { RENDER_IMPLEMENTATION } from './ids';
import { roundHalfEven } from './npy';
import { ACCEPT, type Attempted, type AuditFacts, goodEnough, MAX_REPAIRS, nextStep, type Option, takeStep, TIGHTEN, TRY } from './repair';
import { aSourceStart, bSourceEnd, heardWarp, type Part, SAMPLE_RATE, type TransitionScript, Warp } from './script';
import { scriptFromJson, scriptToJson, writeSourceRef } from './scriptJson';
import { neededWindows } from './windows';

/** Planner moves that need the timing of sung words, which a device's facts do not carry
 * (cloud/plannerMoves.ts: exits.py throws A's last sung word into a delay). */
export const NEEDS_WORDS: ReadonlySet<string> = new Set(['delay_throw']);
/** A script's stems may take the time left less this, so the fallback cut can still be made. */
export const STEM_RESERVE_MS = 20_000;
/** A clip may be at most this much louder than the louder of the songs around it. */
export const LOUDER_ALLOWED_DB = 2;
/** ...and at least this much as loud as the quieter, or it is close to silence. */
export const QUIETER_ALLOWED_DB = 20;
/** How much native song either side of the clip its loudness is compared with. */
const NEIGHBOUR_SECONDS = 10;

/** A decoded song as the maker reads it: an AudioBuffer, or a double in tests. */
export type SongAudio = {
  songId: number;
  audio: { length: number; sampleRate: number; numberOfChannels: number; getChannelData(channel: number): Float32Array };
  /** The linear level it plays at here (1 when unmeasured). */
  level: number;
};

/** One of the planner's ranked options; `script` undefined when the answer did not carry it (it
 * is fetched by index), null when the recipe built none there. */
export type RankedOption = { index: number; option: Option; script?: string | null };

export type MakerRender = (
  script: string,
  sources: RenderSeamSource[],
  options: { signal?: AbortSignal; timeoutMs: number; vocalSpans?: VocalSpans },
) => Promise<RenderSeamResponse>;

/** The voices of the stem windows a script names (dsp/stems/named.ts `NamedStems`). */
export type MakerStems = {
  /** Why no stem can be split on this device now, or null. */
  cannotSplit(): string | null;
  /** The window's voice, split on this device when it never was; null when it cannot be had. */
  voice(window: NamedWindow, signal?: AbortSignal): Promise<Voice | null>;
};

/** Where someone sings in a stretch of a song split ahead of the seam (the player's prefetched
 * windows), in song seconds. */
export type HeardSpans = { from: number; to: number; spans: readonly Span[] };

/** The windows a take split, by `windowKey`, with the voice of each. */
export type SplitVoices = ReadonlyMap<string, { window: NamedWindow; voice: Voice }>;

export type MakerInput = {
  options: readonly RankedOption[];
  fallback: { option: Option; script: string | null } | null;
  maxRepairs?: number;
  a: SongAudio;
  b: SongAudio;
  render: MakerRender;
  fetchScript(index: number): Promise<string | null>;
  /** Optional sensed singing spans (in song seconds) for audit vocal-overlap checks. */
  vocalSpans?: VocalSpans;
  /** The device's stems, for scripts that name stem windows; null or absent when none split here. */
  stems?: MakerStems | null;
  /** Singing in the stems split ahead: A's last stretch and B's first (`spansFor`). */
  heard?: { a?: HeardSpans | null; b?: HeardSpans | null };
  /** The warp stretcher the render worker is asked for (renderWorker.ts `stretch`): 'signalsmith'
   * with `render.device_stretch` named on, which takes any length of song, so a long blend is
   * rendered; else WSOLA, which takes a minute at most, so an option stretching more is stepped
   * over before anything is sent. A worker that cannot load Signalsmith stretches with WSOLA and
   * refuses the longer stretch itself (T-20261126-afe7). */
  stretch?: 'signalsmith';
  /** Epoch milliseconds by which a clip must be made. */
  deadline: number;
  now?: () => number;
  signal?: AbortSignal;
};

/** One option as it went: rendered (its kept take's facts), or stepped over and why. */
export type TakeRecord = { option: number | 'fallback'; move: string; facts: AuditFacts | null; skipped?: string; tightened?: boolean; ms: number };

export type MadeSeam = {
  status: 'clip';
  rendered: RenderedClip;
  move: string;
  option: number | 'fallback';
  facts: AuditFacts;
  passed: boolean;
  nearMiss: boolean;
  fellBack: boolean;
  /** The script expects the two songs' beats to line up (a blend, not a cut). */
  beatsAligned: boolean;
  /** What it used beyond its move, as its script's finishing passes listed it (`meta.techniques`,
   * planner_core/techniques.py), for the mix so far (planner.mix_variety). A clip kept from
   * before this was recorded has none. */
  techniques?: string[];
  /** The variation of its move the script was made with (`meta.variations[move].name`,
   * planner_core/variations): the account learns the member's Good and Bad by it. None for a
   * move without variations. */
  variation?: string;
  /** The audit's unjudged numbers (`AuditReport.measures`): kick lag and switch step. A clip kept
   * from before they were measured has none. */
  measures?: Record<string, number>;
  attempts: TakeRecord[];
  tookMs: number;
  implementation: string;
};
export type NoSeam = { status: 'none'; reason: string; attempts: TakeRecord[]; tookMs: number; implementation: string };

type Ready = { kind: 'ready'; script: TransitionScript; clip: Float32Array[]; facts: AuditFacts; measures?: Record<string, number>; implementation: string; tightened: boolean };
type Take = Ready | { kind: 'skipped'; reason: string } | { kind: 'stopped'; reason: string };
type Split = { kind: 'split'; voices: SplitVoices };

/** A script's `meta.techniques`: names only, at most 16, as the planning routes take them. */
const listedTechniques = (value: unknown): string[] => (Array.isArray(value) ? value.filter((name): name is string => typeof name === 'string').slice(0, 16) : []);
/** The name of the variation of `move` a script's `meta.variations` lists
 * (`variations.recorded_name`), or undefined. */
export function variationOf(meta: TransitionScript['meta'], move: string): string | undefined {
  const listed = meta.variations;
  const entry = listed && typeof listed === 'object' && !Array.isArray(listed) ? (listed as Record<string, unknown>)[move] : undefined;
  const name = entry && typeof entry === 'object' && !Array.isArray(entry) ? (entry as Record<string, unknown>).name : undefined;
  return typeof name === 'string' && name ? name : undefined;
}
const dbOf = (level: number): number => (level > 0 && Number.isFinite(level) ? 20 * Math.log10(level) : 0);

/** The most seconds of one song any part's warp stretches, with the half second the stretcher reads
 * either side (`stretchToWarp`); 0 when nothing is stretched. */
export function longestStretch(script: TransitionScript): number {
  let longest = 0;
  for (const part of [script.a, script.b, ...script.extras]) {
    const warp = heardWarp(part);
    if (!warp.isIdentity) longest = Math.max(longest, warp.source[warp.source.length - 1] - warp.source[0] + 1);
  }
  return longest;
}

/** Why this device cannot render this script, or null. A stem part plays only from a window this
 * device splits itself, its voice or the band under it; a key move is the renderer's to play or
 * refuse (engine.ts PLAYS). WSOLA stretches a minute of song at most, so a longer stretch is
 * stepped over unless the render is asked for Signalsmith Stretch, which takes any length
 * (`MakerInput.stretch`; T-20261126-afe7). */
export function cannotRender(script: TransitionScript, move: string, a: SongAudio, b: SongAudio, stems?: MakerStems | null, stretch?: MakerInput['stretch']): string | null {
  const parts = [script.a, script.b, ...script.extras];
  const stemParts = parts.filter((part) => part.source.role === 'stem');
  if (stemParts.length) {
    if (!stems) return 'it needs a stem this device does not have';
    if (stemParts.some((part) => !NAMED_STEMS.has(part.source.stem ?? '') || !namedWindow(part.source))) return 'it needs a stem this device does not split';
    const why = stems.cannotSplit();
    if (why) return `it needs stems, and ${why.charAt(0).toLowerCase()}${why.slice(1).replace(/\.$/, '')}`;
  }
  if (NEEDS_WORDS.has(move) || script.meta.wordplay === true) return 'it needs the timing of sung words';
  if (script.a.source.song !== a.songId || script.b.source.song !== b.songId || parts.some((part) => part.source.song !== a.songId && part.source.song !== b.songId)) {
    return 'its plan names other songs';
  }
  if (stretch !== 'signalsmith' && longestStretch(script) > STRETCH_MAX_WINDOW_SECONDS) return 'it changes the speed of more than a minute of a song';
  return null;
}

/** The script with each part at the level its song plays at here. */
export function atLevels(script: TransitionScript, a: SongAudio, b: SongAudio): TransitionScript {
  const level = (part: Part): Part => ({ ...part, facts: { ...part.facts, gainDb: dbOf(part.source.song === a.songId ? a.level : b.level) } });
  return { ...script, a: level(script.a), b: level(script.b), extras: script.extras.map(level) };
}

/** `tighten_beats`' second take: every part of B's song read `offset` seconds earlier, so B plays
 * that much later (`Warp(part.warp.output, part.warp.source - offset)`). */
export function tightened(script: TransitionScript, offset: number): TransitionScript {
  const song = script.b.source.song;
  const later = (part: Part): Part => (part.source.song !== song ? part : { ...part, warp: new Warp(part.warp.output, part.warp.source.map((time) => time - offset)) });
  return { ...script, b: later(script.b), extras: script.extras.map(later) };
}

/** The windows of the two decoded songs this script reads, stereo at 44,100 Hz, made for this
 * call alone. Decoded songs at another device rate (e.g. 48,000 Hz) have only the needed windows
 * cleanly resampled into 44,100 Hz so rendering works on every sound card. */
export function sourcesFor(script: TransitionScript, a: SongAudio, b: SongAudio, voices?: SplitVoices): RenderSeamSource[] {
  return neededWindows(script).map(({ ref, from, to }) => {
    const song = ref.song === a.songId ? a.audio : b.audio;
    if (ref.role === 'stem') {
      // a named window's voice, or the band under it: the song's own window less that voice
      const window = namedWindow(ref);
      const voice = window ? voices?.get(windowKey(window))?.voice : undefined;
      if (!voice) throw new Error(`no stem was split here for ${JSON.stringify(writeSourceRef(ref))}`);
      const length = voice.channels[0].length;
      const end = Math.min(Math.max(to, from), length);
      const start = Math.min(from, end);
      const channels: Float32Array[] = ref.stem === 'band'
        ? bandSlice(song, voice, start, end)
        : [voice.channels[0].slice(start, end), voice.channels[1].slice(start, end)];
      return { ref: writeSourceRef(ref), channels, offset: start, length };
    }
    if (song.sampleRate === SAMPLE_RATE) {
      const end = Math.min(Math.max(to, from), song.length);
      const left = song.getChannelData(0).slice(from, end);
      const right = song.numberOfChannels > 1 ? song.getChannelData(1).slice(from, end) : left.slice();
      return { ref: writeSourceRef(ref), channels: [left, right], offset: from, length: song.length };
    }
    const rate = song.sampleRate;
    const padSamples = Math.ceil(0.01 * rate);
    const srcFrom = Math.max(0, Math.floor((from / SAMPLE_RATE) * rate) - padSamples);
    const srcTo = Math.min(song.length, Math.ceil((Math.max(to, from) / SAMPLE_RATE) * rate) + padSamples);
    const rawLeft = song.getChannelData(0).slice(srcFrom, srcTo);
    const rawRight = song.numberOfChannels > 1 ? song.getChannelData(1).slice(srcFrom, srcTo) : rawLeft;
    const left = resample(rawLeft, rate, SAMPLE_RATE);
    const right = song.numberOfChannels > 1 ? resample(rawRight, rate, SAMPLE_RATE) : left.slice();
    const offset = Math.round((srcFrom * SAMPLE_RATE) / rate);
    const length = Math.round((song.length * SAMPLE_RATE) / rate);
    return { ref: writeSourceRef(ref), channels: [left, right], offset, length };
  });
}

/** The song seconds `part`'s song plays during the overlap, earliest first. */
function heardDuring(script: TransitionScript, side: 'a' | 'b'): [number, number] {
  const warp = script[side].warp;
  const [start, end] = script.overlap;
  const one = warp.sourceAt(start);
  const two = warp.sourceAt(end);
  return [Math.min(one, two), Math.max(one, two)];
}

/** Who sings where, for this script's audit (D4), in song seconds per side. A side whose song
 * this take split hears it from those voices, the windows its own script named; otherwise from
 * the stems split ahead (`heard`), only where they cover all that side plays in the overlap;
 * otherwise from `given`. A side with none is left out, and the audit takes its careful path. */
export function spansFor(script: TransitionScript, voices?: SplitVoices, heard?: MakerInput['heard'], given?: VocalSpans): VocalSpans {
  const found: { a?: Span[]; b?: Span[] } = {};
  for (const { window, voice } of voices?.values() ?? []) {
    const side = window.songId === script.a.source.song ? 'a' : window.songId === script.b.source.song ? 'b' : null;
    if (side) found[side] = [...(found[side] ?? []), ...voiceSpans(voice)].sort((one, two) => one[0] - two[0]);
  }
  const spans: { a?: ReadonlyArray<readonly [number, number]>; b?: ReadonlyArray<readonly [number, number]> } = { ...found };
  for (const side of ['a', 'b'] as const) {
    if (spans[side]) continue;
    const ahead = heard?.[side];
    const [lo, hi] = heardDuring(script, side);
    if (ahead && ahead.from <= lo + 1e-6 && hi <= ahead.to + 1e-6) spans[side] = ahead.spans;
    else if (given?.[side]) spans[side] = given[side];
  }
  return spans;
}

function clampUnit(signal: Float32Array): Float32Array {
  for (let index = 0; index < signal.length; index += 1) {
    const value = signal[index];
    if (value > 1) signal[index] = 1;
    else if (value < -1) signal[index] = -1;
  }
  return signal;
}

function rms(channels: readonly Float32Array[], from: number, to: number, scale = 1): number {
  let sum = 0;
  let count = 0;
  for (const channel of channels) {
    for (let index = Math.max(0, from); index < Math.min(to, channel.length); index += 1) {
      const value = channel[index] * scale;
      sum += value * value;
      count += 1;
    }
  }
  return count ? Math.sqrt(sum / count) : 0;
}

const songChannels = (song: SongAudio['audio']): Float32Array[] => Array.from({ length: Math.min(2, song.numberOfChannels) }, (_, channel) => song.getChannelData(channel));
const decibels = (value: number): number => 20 * Math.log10(Math.max(value, 1e-9));

/** Whether the clip is much louder or quieter than the native songs it joins, at their levels. */
export function loudnessProblem(clip: readonly Float32Array[], a: SongAudio, aStart: number, b: SongAudio, bEnd: number): string | null {
  const rate = a.audio.sampleRate || SAMPLE_RATE;
  const span = Math.round(NEIGHBOUR_SECONDS * rate);
  const before = decibels(rms(songChannels(a.audio), aStart - span, aStart, a.level));
  const after = decibels(rms(songChannels(b.audio), bEnd, bEnd + span, b.level));
  const level = decibels(rms(clip, 0, clip[0].length));
  if (level > Math.max(before, after) + LOUDER_ALLOWED_DB) return 'it came out louder than the songs around it';
  if (level < Math.min(before, after) - QUIETER_ALLOWED_DB) return 'it came out close to silent';
  return null;
}

/** Make the transition from A into B, or say why there is none. Never throws. */
export async function makeSeam(input: MakerInput): Promise<MadeSeam | NoSeam> {
  const now = input.now ?? (() => Date.now());
  const started = now();
  const attempts: TakeRecord[] = [];
  const heard: Attempted[] = [];
  const implementation = RENDER_IMPLEMENTATION;
  const none = (reason: string): NoSeam => ({ status: 'none', reason, attempts, tookMs: now() - started, implementation });
  const { a, b } = input;
  const targetRate = a.audio.sampleRate;
  if (!(Number.isInteger(targetRate) && targetRate > 0) || b.audio.sampleRate !== targetRate) {
    return none(`the songs play at ${a.audio.sampleRate} Hz and ${b.audio.sampleRate} Hz, which do not match`);
  }
  const aDuration = a.audio.length / targetRate;

  const renderOnce = async (script: TransitionScript, voices?: SplitVoices): Promise<RenderSeamResponse | { status: 'stopped'; reason: string }> => {
    const left = input.deadline - now();
    if (input.signal?.aborted) return { status: 'stopped', reason: 'it was no longer wanted' };
    if (left <= 0) return { status: 'stopped', reason: 'it ran out of time' };
    const withDuration = typeof script.meta.a_duration === 'number'
      ? script
      : { ...script, meta: { ...script.meta, a_duration: aDuration } };
    const spans = spansFor(withDuration, voices, input.heard, input.vocalSpans);
    try {
      return await input.render(scriptToJson(withDuration), sourcesFor(withDuration, a, b, voices), {
        signal: input.signal,
        timeoutMs: left,
        ...(spans.a || spans.b ? { vocalSpans: spans } : {}),
      });
    } catch (problem) {
      return { status: 'stopped', reason: input.signal?.aborted ? 'it was no longer wanted' : `it ran out of time (${problem instanceof Error ? problem.message : String(problem)})` };
    }
  };

  /** The voices of the windows a script names, split here, or why the take is stepped over. Their
   * split may use the time left less what the fallback cut needs. */
  const split = async (windows: NamedWindow[]): Promise<Split | Take> => {
    const stems = input.stems;
    if (!stems) return { kind: 'skipped', reason: 'it needs a stem this device does not have' };
    if (input.signal?.aborted) return { kind: 'stopped', reason: 'it was no longer wanted' };
    const left = input.deadline - now() - STEM_RESERVE_MS;
    if (left <= 0) return { kind: 'skipped', reason: 'there was no time left to split its stems' };
    let timer: ReturnType<typeof setTimeout> | undefined;
    const late = new Promise<null>((done) => { timer = setTimeout(() => done(null), left); });
    const found = await Promise.race([Promise.all(windows.map((window) => stems.voice(window, input.signal))), late]);
    clearTimeout(timer);
    if (input.signal?.aborted) return { kind: 'stopped', reason: 'it was no longer wanted' };
    if (!found) return { kind: 'skipped', reason: 'its stems were not split in time' };
    if (found.some((voice) => !voice)) return { kind: 'skipped', reason: 'its stems could not be split here' };
    return { kind: 'split', voices: new Map(windows.map((window, at) => [windowKey(window), { window, voice: found[at] as Voice }])) };
  };

  /** Render and audit one script, with the beats tightened once when they missed. */
  const take = async (text: string | null, move: string): Promise<Take> => {
    if (!text) return { kind: 'skipped', reason: 'the planner built no transition there' };
    let script: TransitionScript;
    try {
      script = scriptFromJson(text);
    } catch {
      return { kind: 'skipped', reason: 'its plan could not be read' };
    }
    const why = cannotRender(script, move, a, b, input.stems, input.stretch);
    if (why) return { kind: 'skipped', reason: why };
    script = atLevels(script, a, b);
    let voices: SplitVoices | undefined;
    const windows = namedWindows([script.a, script.b, ...script.extras].map((part) => part.source));
    if (windows.length) {
      const got = await split(windows);
      if (got.kind !== 'split') return got;
      voices = got.voices;
    }
    const first = await renderOnce(script, voices);
    if (first.status === 'stopped') return { kind: 'stopped', reason: first.reason };
    if (first.status !== 'ready') return { kind: 'skipped', reason: `it could not be made here: ${first.reason}` };
    const kept: Ready = { kind: 'ready', script, clip: first.clip, facts: first.facts, measures: first.report.measures, implementation: first.implementation, tightened: false };
    if (takeStep(first.facts).action !== TIGHTEN || first.beatOffset === null) return kept;
    const again = tightened(script, first.beatOffset);
    const second = await renderOnce(again, voices);
    if (second.status === 'stopped') return second.reason === 'it was no longer wanted' ? { kind: 'stopped', reason: second.reason } : kept;
    if (second.status !== 'ready') return kept;
    return takeStep(first.facts, second.facts).take === 1
      ? { kind: 'ready', script: again, clip: second.clip, facts: second.facts, measures: second.report.measures, implementation: second.implementation, tightened: true }
      : kept;
  };

  const finish = (made: Ready, option: number | 'fallback', move: string, fellBack: boolean): MadeSeam | NoSeam => {
    const { script, clip } = made;
    if (clip.length !== 2 || clip[0].length !== roundHalfEven(script.duration * SAMPLE_RATE) || clip[1].length !== clip[0].length) {
      return none('the transition came back the wrong length');
    }
    const outClip = targetRate === SAMPLE_RATE
      ? clip
      : clip.map((channel) => clampUnit(resample(channel, SAMPLE_RATE, targetRate)));
    const aStartSample = roundHalfEven(aSourceStart(script) * targetRate);
    const bEndSample = roundHalfEven(bSourceEnd(script) * targetRate);
    const loud = loudnessProblem(outClip, a, aStartSample, b, bEndSample);
    if (loud) return none(loud);
    const rendered: RenderedClip = {
      channels: outClip,
      sampleRate: targetRate,
      aStartSample,
      bEndSample,
      levels: { a: a.level, b: b.level },
      switchAt: script.overlap[1],
      bWarp: { output: Array.from(script.b.warp.output), source: Array.from(script.b.warp.source) },
      implementation: made.implementation,
    };
    return {
      status: 'clip', rendered, move, option, facts: made.facts, passed: made.facts.passed,
      nearMiss: !made.facts.passed && goodEnough(made.facts), fellBack, beatsAligned: script.expectsBeatsAligned, techniques: listedTechniques(script.meta.techniques),
      ...(variationOf(script.meta, move) ? { variation: variationOf(script.meta, move) } : {}),
      ...(made.measures ? { measures: made.measures } : {}),
      attempts, tookMs: now() - started, implementation: made.implementation,
    };
  };

  const options = input.options.map((ranked) => ranked.option);
  // the closest near miss (`goodEnough`: only checks that proved stricter than the ear, each
  // within its slack), fewest failures first, then least over its limits
  let held: { made: Ready; option: number; move: string; fails: number; over: number } | null = null;
  let step = nextStep(options, heard, input.maxRepairs ?? MAX_REPAIRS);
  while (step.action === TRY && step.option !== null) {
    const index = step.option;
    const ranked = input.options[index];
    const move = ranked.option.move;
    const began = now();
    let text = ranked.script;
    if (text === undefined) {
      try {
        text = await input.fetchScript(ranked.index);
      } catch {
        text = null;
      }
    }
    const made = await take(text ?? null, move);
    if (made.kind === 'stopped') return none(made.reason);
    if (made.kind === 'skipped') {
      attempts.push({ option: index, move, facts: null, skipped: made.reason, ms: now() - began });
      heard.push({ option: index, audit: null });
    } else {
      attempts.push({ option: index, move, facts: made.facts, tightened: made.tightened, ms: now() - began });
      heard.push({ option: index, audit: made.facts });
      if (!made.facts.passed && move !== 'cut_on_one' && goodEnough(made.facts)) {
        const fails = made.facts.failures.length;
        const over = made.facts.failures.reduce((sum, item) => sum + Math.max(0, item.value - item.limit), 0);
        if (!held || fails < held.fails || (fails === held.fails && over < held.over)) held = { made, option: index, move, fails, over };
      }
    }
    step = nextStep(options, heard, input.maxRepairs ?? MAX_REPAIRS);
    if (step.action === ACCEPT && made.kind === 'ready') return finish(made, index, move, false);
  }

  // the fallback (audit D3, the device twin of C2 in planner/choose.py): the planner's fallback is
  // rendered and checked, and a passing fallback always plays. The near miss plays only when it is
  // good enough by the repair rule AND the fallback did not pass (failed, or could not be made); a
  // take that failed by more than the near-miss slack never beats the fallback.
  const began = now();
  const cutMove = input.fallback?.option.move ?? 'cut_on_one';
  const cut = input.fallback ? await take(input.fallback.script, cutMove) : { kind: 'skipped' as const, reason: 'the planner sent no fallback' };
  if (cut.kind === 'stopped') return held && !input.signal?.aborted ? finish(held.made, held.option, held.move, false) : none(cut.reason);
  attempts.push({ option: 'fallback', move: cutMove, facts: cut.kind === 'ready' ? cut.facts : null, skipped: cut.kind === 'skipped' ? cut.reason : undefined, tightened: cut.kind === 'ready' ? cut.tightened : undefined, ms: now() - began });
  if (cut.kind === 'ready' && cut.facts.passed) return finish(cut, 'fallback', cutMove, true);
  if (held) return finish(held.made, held.option, held.move, false);
  if (cut.kind === 'ready') return finish(cut, 'fallback', cutMove, true);
  return none(cut.kind === 'skipped' ? `no transition could be made: ${cut.reason}` : 'no transition could be made');
}
