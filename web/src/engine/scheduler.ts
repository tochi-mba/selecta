import {
  CROSSFADE_IMPLEMENTATION,
  FALLBACK_FADE_SECONDS,
  fadeInPoints,
  fadeOutPoints,
  SEAM_FADE_SECONDS,
} from '../dsp/crossfade';
import { applySends, canMakeEffects, makeReturns, type EffectReturn } from '../dsp/seamEffects';
import { applyMoves, applyRate, canMakeMoves, makeMovesChain, makePhaseMatch, type MovesChain } from '../dsp/seamMoves';
import type { RenderedClip, SeamEvent, SeamSchedule, SeamStretch, StretchedClip } from '../dsp/seams';
import { warpAt, type StemLayer } from '../dsp/stemMoves/types';
import { rampSourceSeconds } from '../dsp/stretchLimits';
import type { EngineGraph } from './graph';
import { endsAt, heardAt, heardSecond, heardLength, origin, sourceAt } from './layerClock';
import { mergePlace, type MergedPlace, type SongKey } from './programmeMerge';
import { bSecondAt, renderedJoins, renderedProblem } from './renderedSeam';
import { entryRamp, START_LEAD, unusable } from './schedulerChecks';
import { addClipTo, applyPoints, dropClip, dropRendered, playStems, stemAudio, stopSource, type Clip, type Rendered, type StemVoice } from './schedulerParts';
import { askEdit, editMemory, playEdits, seekMs, settledAt, stopSong, type Edited, type EditsProvider } from './schedulerEdits';
import type { EngineStore } from './state';

/** The playback core, modelled on player.ts's SetPlayer tick (ADR-0457, ADR-0459 Tier 1).
 *
 * Tracks play in index order with no gaps: a short tick schedules the current and the next
 * source on the sound card's own clock (context.currentTime), so a busy main thread cannot make
 * it stutter. Every transition uses the equal-power curves of dsp/crossfade.ts:
 *  - with a seam provider, the next song enters on the provider's dsp/seams.ts SeamSchedule
 *    (a beatmatched seam, or the schedule's own 3 s fade when analysis was not confident);
 *  - when a provider gives no usable schedule (none, or one whose start has passed), the
 *    fallback is a 3 s equal-power fade into the end of the current song;
 *  - with no provider at all, songs meet gaplessly with the 30 ms seam crossfade on the exact
 *    boundary, as player.ts does;
 *  - when the next song decodes too late for any of that, it fades in over 3 s rather than
 *    leaving silence (player.ts END_FADE).
 * A stretched entry (dsp/seams.ts SeamStretch) plays as the Python engine's `in_context` does:
 * B's layer gets a second source, the pre-rendered clip of B stretched to A's tempo, which starts
 * with the seam and hands over to native B with a 30 ms crossfade once it has eased back to B's
 * own tempo. Both sources feed the same move chain and fader; only native B's end tears the layer
 * down, and native B stays the layer's `source`, so the next seam analyses B's own audio.
 * A stem move (dsp/stemSchedule.ts) plays each stem as its own source with its own move chain,
 * fader and echo send: A's full mix hands to A's stems, and B's stems (already stretched onto
 * A's bars) hand to B's full mix at the plan's handover, both through the schedule's ordinary
 * gain events. The stem sources hang off B's layer, so a stop or a new start silences them with
 * it, and native B stays the layer's `source`.
 * Pause suspends the context, which freezes its clock, so position accounting stays truthful
 * through a pause. A generation counter makes every await re-check whether it still speaks for
 * the newest start; a stale continuation schedules nothing, so there are never two overlapping
 * schedules.
 * A live merge (cloud.live_merge, `merge`) changes the mix under the playing song without a new
 * start: the song plays on, a planned next that is no longer next is taken back before it is heard
 * and the right one planned, and a transition already sounding plays out first.
 */

export const SEAM_FADE = SEAM_FADE_SECONDS;
export const END_FADE = FALLBACK_FADE_SECONDS;
export const TICK_MS = 50;
/** What the player says when no song left in the mix can be opened here; a shell may draw its own banner for it. */
export const NOTHING_PLAYABLE_NOTICE = 'None of the songs left in this mix can play on this device right now. Connect your music in Library, then press Play.';
export const LOAD_NEXT_WITHIN = 45;
/** With `planAhead`, the next transition is planned once this much of a song has played. */
export const PLAN_AHEAD_AFTER = 1;
/** The first song of a start waits at most this long for its level, so Play stays quick. */
export const FIRST_LEVEL_WAIT_MS = 2500;

/** What loading a track by index came to. 'missing' means past the end of the list; 'failed'
 * means the file could not be resolved or decoded and is excluded from the mix (ADR-0457:
 * never silence inside a seam, never a silent substitution). */
export type LoadedTrack =
  /** `level`: the gain the song must play at (a cloud song's, media/resolve.ts); measured when absent. */
  | { kind: 'buffer'; buffer: AudioBuffer; level?: number; songId?: number | string }
  | { kind: 'missing' }
  | { kind: 'failed'; error: string };

export type SchedulerTimers = {
  set(run: () => void, everyMs: number): number;
  clear(id: number): void;
};

/** What a seam provider is asked: the outgoing and incoming songs, decoded. */
export type SeamRequest = {
  fromIndex: number; from: AudioBuffer; toIndex: number; to: AudioBuffer;
  /** The linear level each song plays at here, so a clip rendered ahead is made at the same. */
  fromLevel?: number; toLevel?: number;
};
/** Builds the dsp/seams.ts schedule for one transition (from the analysis it holds), or null
 * when it has none prepared. Times in the schedule are on the outgoing song's own timeline. */
export type SeamProvider = ((request: SeamRequest) => SeamSchedule | null | Promise<SeamSchedule | null>) & {
  /** Release provider-owned workers or other long-lived resources when its speaker ends. */
  dispose?: () => void;
};

/** Which transition actually ran, so a surface can name it honestly (ADR-0459). */
export type TransitionKind = 'seam_schedule' | 'boundary' | 'fallback_fade' | 'late_fade';
export type Transition = {
  kind: TransitionKind;
  implementation: string;
  /** The schedule's own kind, when one was used. */
  seamKind?: SeamSchedule['kind'];
  /** Why the schedule was not used, or why it fell back to a fade itself. */
  reason?: string;
};

export type SchedulerDeps = {
  graph: EngineGraph;
  store: EngineStore;
  load(index: number): Promise<LoadedTrack>;
  /** Intentional suspend (a pause), never confused with a system interruption. */
  hold(): Promise<void>;
  /** Resume within a gesture; reports whether the context actually runs. */
  wake(): Promise<boolean>;
  seam?: SeamProvider;
  timers?: SchedulerTimers;
  /** cloud.seam_lead: plan the next transition as soon as a song starts, not LOAD_NEXT_WITHIN
   * before it ends. A 16-bar blend at 120 BPM starts up to 50 s before the end, so planning at
   * 45 s left prepared many seams too late and they fell back to a 3 s fade. */
  planAhead?: () => boolean;
  /** devices.background_play, read as it runs. A hidden page's timers may wake once a minute or
   * not at all, but events from the audio thread still arrive, so each moment that matters (a
   * hand-over, the time to plan the next one, the end of the set) is also marked by a silent
   * one-sample source ending on the audio clock, which runs the tick. A hand-over tells the store,
   * so the page and the lock screen hear of the new song without a timer. A refused wake reports
   * the output as interrupted, so a remote is told the speaker cannot make sound, and a wake that
   * works ends that. Off: timers only, as before. */
  background?: () => boolean;
  /** cloud.seam_lead: the linear gain a song plays at so every song sits at one level
   * (engine/level.ts, -14 LUFS as local mode's SongInfo.gain_db). 1 when absent. */
  level?: (buffer: AudioBuffer) => Promise<number>;
  /** planner.song_edits: the playing song's edit between its seams, asked as the transition out
   * of it is planned (schedulerEdits.ts). Without it every song plays straight. */
  edits?: EditsProvider;
};

/** `detached`: the playing song is no longer in the mix; it plays out, and the song at `index` comes next.
 * `heard` (planner.song_edits): with an edit playing, how far into the song as it plays and how
 * long it plays, in milliseconds; `offsetMs` stays the song's own time. */
export type SchedulerPosition = { index: number; offsetMs: number; paused: boolean; songId?: number | string; detached?: true; heard?: { offsetMs: number; lengthMs: number; spans: Edited['spans'] } };

/** What a live merge came to (programmeMerge.ts MergedPlace): `kept`, the planned next song was
 * already the right one; `held`, a transition already sounding plays out first, and the mix is
 * merged again from the song coming in. */
export type MergeOutcome = MergedPlace & { kept: boolean; held: boolean };

/** Said as the reason a removed song's transition is a plain fade (as local mode's player.ts):
 * a seam listed in the mix leads from another song. */
export const LEFT_THE_MIX = 'the playing song left the mix, so it ends on a plain fade';

export type Scheduler = {
  start(index: number, offsetMs: number, playing: boolean): Promise<void>;
  /** cloud.live_merge: the mix (`order`, song ids by position) changed under the playing song,
   * which was playing from `before` when that is known. The playing song keeps playing and is
   * found again by its id; a planned next that is no longer next is taken back before it sounds
   * and the right one planned (a seam if one is ready in time, else the fallback fade). Null when
   * nothing plays, or the song that plays is not known by id. */
  merge?(order: readonly SongKey[], before?: readonly SongKey[]): MergeOutcome | null;
  stop(fadeMs: number): void;
  pause(): Promise<void>;
  resume(): Promise<void>;
  position(): SchedulerPosition | null;
  playing(): boolean;
  /** The most recently planned transition, or null. */
  lastTransition(): Transition | null;
  /** What the playing song's hand-overs really are, read only (see SchedulerClock). */
  clock?(): SchedulerClock | null;
  dispose(): void;
};

/** Read only, for surfaces: what the audio graph was really given, so a screen can follow the
 * hand-over that plays rather than the one that was asked for. All times are seconds. `length` is
 * the playing song's decoded length. `next` is when the next song becomes audible, in the playing
 * song's time, and that song's decoded length. `entered` is set when the playing song came in over
 * a transition: the song it came out of, the point in that song where it entered, that song's
 * decoded length, and how long the playing song has been audible since. */
export type SchedulerClock = {
  length: number;
  next: { index: number; at: number; length: number } | null;
  entered: { fromIndex: number; fromAt: number; fromLength: number; heard: number } | null;
};

/** `moves` is the seam move chain (dsp/seamMoves.ts), present when a seam provider may ask for
 * EQ or filter moves and the context can build it; neutral until a schedule moves it.
 * `level` is the gain the song really plays at (1 when unmeasured), for a rendered seam's check. */
type Layer = { source: AudioBufferSourceNode; gain: GainNode; level: number; moves?: MovesChain; clip?: Clip; stems?: StemVoice[]; rendered?: Rendered; edits?: Edited };
/** While a stretched clip plays, where in the song the listener is; native B's own clock
 * (`startedAt`, `offset`) is exact from `until` on. */
type Entering = { until: number; position(now: number): number };
/** `came` is noted when the song entered over a transition, only so clock() can report it. */
type Came = { fromIndex: number; fromSongId?: number | string; fromAt: number; fromLength: number; heardAt: number };
/** `detached` (cloud.live_merge): removed from the mix while it played; the song at `index` comes next. */
type Current = Layer & { index: number; songId?: number | string; startedAt: number; offset: number; duration: number; entering?: Entering; came?: Came; detached?: boolean; settles?: number };
/** `at` is when the song becomes audible; `startedAt`/`offset` are native B's own clock. For a
 * live merge (cloud.live_merge): `layer` is B's own layer, `begins` the first moment the
 * transition changes anything the listener hears, and `tails` the echo returns it hung on A. */
type Planned = Layer & { index: number; songId?: number | string; at: number; startedAt: number; offset: number; duration: number; entering?: Entering; layer: Layer; begins: number; tails: EffectReturn[]; settles: number };
type Entered = { at: number; startedAt: number; offset: number; entering?: Entering };

export function createScheduler(deps: SchedulerDeps): Scheduler {
  const context = deps.graph.context;
  const timers: SchedulerTimers = deps.timers ?? {
    set: (run, everyMs) => window.setInterval(run, everyMs),
    clear: (id) => window.clearInterval(id),
  };

  let generation = 0;
  let current: Current | null = null;
  let planned: Planned | null = null;
  let planning = false;
  // cloud.live_merge: a merge drops any plan still loading for the old next song
  let planEpoch = 0;
  // cloud.live_merge: an order heard while a transition already sounded, merged from the song coming in
  let pendingOrder: { order: readonly SongKey[]; before?: readonly SongKey[] } | null = null;
  let atEnd = false;
  let holdWanted = false;
  let timer: number | null = null;
  let disposed = false;
  // Suspends and resumes are serialised: a pause's suspend that is still in flight when a new
  // start wakes the context would otherwise land afterwards and silence the new song.
  let holding: Promise<void> = Promise.resolve();
  const hold = (): Promise<void> => {
    const made = deps.hold();
    holding = made.catch(() => undefined); // holding only orders later work; the caller gets made and its failure
    return made;
  };
  let transition: Transition | null = null;
  const edited = editMemory();
  const layers = new Set<Layer>();
  // echo and wash returns, by the source that feeds them: a tail rings on after its song stops
  const tails = new Map<AudioBufferSourceNode, EffectReturn[]>();
  // tails still ringing after their song stopped; a pause or stop silences them at once
  const ringing = new Set<EffectReturn>();
  const letRing = (source: AudioBufferSourceNode) => {
    const returns = tails.get(source);
    if (!returns) return;
    tails.delete(source);
    for (const made of returns) {
      ringing.add(made);
      globalThis.setTimeout(() => { if (ringing.delete(made)) made.dispose(); }, Math.ceil(made.tailSeconds * 1000) + 100);
    }
  };
  const cutTails = (source: AudioBufferSourceNode) => {
    for (const made of tails.get(source) ?? []) made.dispose();
    tails.delete(source);
  };

  const layer = (buffer: AudioBuffer, index: number, level = 1): Layer => {
    const source = context.createBufferSource();
    source.buffer = buffer;
    const gain = context.createGain();
    const moves = deps.seam && canMakeMoves(context) ? makeMovesChain(context) : undefined;
    if (moves) {
      source.connect(moves.input);
      moves.output.connect(gain);
    } else {
      source.connect(gain);
    }
    // the song's own level sits after its fader, so seam gain curves keep meaning 0 to 1
    const levelled = level !== 1 && Number.isFinite(level) && level > 0 ? context.createGain() : null;
    if (levelled) {
      levelled.gain.value = level;
      gain.connect(levelled);
      levelled.connect(index % 2 === 0 ? deps.graph.deckA : deps.graph.deckB);
    } else {
      gain.connect(index % 2 === 0 ? deps.graph.deckA : deps.graph.deckB);
    }
    const made: Layer = { source, gain, moves, level: levelled ? level : 1 };
    layers.add(made);
    source.onended = () => {
      letRing(source);
      source.disconnect();
      dropClip(made);
      dropStems(made);
      dropRendered(made);
      moves?.dispose();
      gain.disconnect();
      levelled?.disconnect();
      layers.delete(made);
    };
    return made;
  };

  const addClip = (made: Layer, clip: StretchedClip): Clip => addClipTo(context, made, clip);

  const dropStems = (made: Layer) => {
    for (const voice of made.stems ?? []) {
      stopSource(voice.source);
      cutTails(voice.source);
      voice.source.disconnect();
      voice.moves?.dispose();
      voice.gain.disconnect();
    }
    made.stems = undefined;
  };

  /** The stem move's sources (schedulerParts.ts), with this scheduler's echo tails. */
  const ring = { tails, letRing };

  const stopAt = (made: Layer, when: number) => {
    if (made.rendered) stopSource(made.rendered.source, when);
    stopSong(made, when);
    if (made.clip) stopSource(made.clip.source, when);
    for (const voice of made.stems ?? []) stopSource(voice.source, when);
  };

  const silence = (made: Layer) => {
    made.gain.gain.cancelScheduledValues(context.currentTime);
    stopSong(made);
    cutTails(made.source);
    made.source.disconnect();
    dropClip(made);
    dropStems(made);
    dropRendered(made);
    made.moves?.dispose();
    made.gain.disconnect();
    layers.delete(made);
  };

  const silenceAll = () => {
    for (const made of [...layers]) silence(made);
    for (const made of ringing) made.dispose();
    ringing.clear();
    current = null;
    planned = null;
    pendingOrder = null;
    atEnd = false;
  };

  const stopTimer = () => {
    if (timer !== null) {
      timers.clear(timer);
      timer = null;
    }
    dropWake();
  };

  // devices.background_play: the one pending audio-clock wake (see SchedulerDeps.background)
  let wakeNode: AudioBufferSourceNode | null = null;
  let wakeWhen = Number.POSITIVE_INFINITY;
  const backgroundOn = () => deps.background?.() === true;
  function dropWake() {
    const node = wakeNode;
    if (!node) return;
    wakeNode = null;
    wakeWhen = Number.POSITIVE_INFINITY;
    node.onended = null;
    stopSource(node);
    node.disconnect();
  }
  /** Make sure a tick runs at `when` on the audio clock, even if no timer fires by then. */
  function wakeAt(when: number) {
    if (!backgroundOn() || !Number.isFinite(when) || typeof context.createBuffer !== 'function') return;
    if (wakeNode && Math.abs(wakeWhen - when) < 0.005) return;
    dropWake();
    try {
      const node = context.createBufferSource();
      // one sample of silence: it makes no sound, and its end is the alarm
      node.buffer = context.createBuffer(1, 1, context.sampleRate);
      node.connect(context.destination);
      node.onended = () => {
        if (wakeNode !== node) return;
        wakeNode = null;
        wakeWhen = Number.POSITIVE_INFINITY;
        node.disconnect();
        tick();
      };
      node.start(Math.max(context.currentTime, when));
      wakeNode = node;
      wakeWhen = when;
    } catch {
      // the timers still run; the wake only helps a page whose timers are held back
    }
  }
  /** The next moment the tick has work: the hand-over, planning the next song, or the set's end. */
  function wakeNext(now: number) {
    if (!backgroundOn() || !current) return;
    if (planned) { wakeAt(planned.at); return; }
    const endAt = endsAt(current);
    if (atEnd) { wakeAt(endAt + 0.05); return; }
    if (planning) return;
    let planAt = heardAt(current, current.duration) - LOAD_NEXT_WITHIN;
    if (deps.planAhead?.() === true) planAt = Math.min(planAt, heardAt(current, PLAN_AHEAD_AFTER));
    if (planAt > now) wakeAt(planAt + 0.05);
  }

  const startTimer = () => {
    if (timer === null) timer = timers.set(tick, TICK_MS);
  };

  const songTime = (): number => {
    if (!current) return 0;
    const now = context.currentTime;
    const played = current.entering && now < current.entering.until
      ? current.entering.position(now)
      : sourceAt(current, now);
    return Math.min(played, current.duration);
  };
  /** planner.song_edits: how far into the edited song and how long it plays (SchedulerPosition). */
  const heardNow = (song: Current, edits: Edited) => ({ offsetMs: Math.round(Math.min(song.entering && context.currentTime < song.entering.until ? songTime() : heardSecond(song, context.currentTime), heardLength(song)) * 1000), lengthMs: Math.round(heardLength(song) * 1000), spans: edits.spans });

  /** Apply a validated schedule: 'a' is the current song, 'b' the entering one. */
  const applySchedule = (schedule: SeamSchedule, from: Current, made: Layer, bOut: AudioNode, audio?: Map<StemLayer, AudioBuffer>): Entered => {
    const base = origin(from);
    const byDeck = (deck: SeamEvent['deck']) => schedule.events
      .filter((event) => event.deck === deck && event.kind === 'gain' && event.value !== undefined)
      .sort((left, right) => left.at - right.at)
      .map((event) => [event.at, event.value as number] as const);
    applyPoints(from.gain.gain, byDeck('a'), base);
    applyPoints(made.gain.gain, byDeck('b'), base);
    // EQ and filter moves; the scripter only sends them to a device whose roster has the chain
    const nyquist = context.sampleRate / 2;
    if (from.moves) applyMoves(from.moves, schedule.events.filter((event) => event.deck === 'a'), base, nyquist);
    if (made.moves) applyMoves(made.moves, schedule.events.filter((event) => event.deck === 'b'), base, nyquist);
    applyRate([from.source, ...(from.edits?.voices.map((voice) => voice.source) ?? [])], schedule.events.filter((event) => event.deck === 'a'), base);
    // echo and wash: the returns hang off A's moves and come back past its fader, so the tail
    // outlives the fade; the scripter only sends effects to a device whose roster has them
    if (schedule.effects && from.moves && canMakeEffects(context)) {
      const out = from.index % 2 === 0 ? deps.graph.deckA : deps.graph.deckB;
      const returns = makeReturns(context, from.moves.output, out, schedule.effects);
      tails.set(from.source, [...(tails.get(from.source) ?? []), ...returns]);
      for (const made of returns) {
        applySends(made, schedule.events.filter((event) => event.deck === 'a' && event.kind === 'send' && event.effect === made.effect), base);
      }
    }
    let entered: Entered = { at: base, startedAt: base, offset: 0 };
    for (const event of schedule.events) {
      if (event.kind === 'start' && event.deck === 'b') {
        const at = base + event.at;
        const stretch = schedule.stretch;
        if (stretch?.clip && made.clip) {
          entered = enterStretched(made, stretch, stretch.clip, at, base, event.at);
        } else {
          entered = { at, startedAt: at, offset: event.sourceAt ?? 0 };
          made.source.start(at, entered.offset);
        }
      } else if (event.kind === 'stop' && event.deck === 'a') {
        stopAt(from, base + event.at + 0.02);
      }
    }
    if (schedule.stems && audio) {
      const { plan } = schedule.stems;
      const aOut = from.index % 2 === 0 ? deps.graph.deckA : deps.graph.deckB;
      playStems(context, made, schedule.stems, audio, base, { a: aOut, b: bOut }, ring);
      // the next song is audible from its first stem; its own clock runs from the handover
      const heard = Math.min(...plan.layers.filter((layer) => layer.side === 'b').map((layer) => layer.from));
      return {
        ...entered,
        at: base + Math.min(heard, plan.handoverToNative.startAt),
        entering: { until: entered.startedAt, position: (now) => warpAt(plan.bWarp, now - base) },
      };
    }
    return entered;
  };

  /** Start B as its stretched clip at `at`, and native B under it 30 ms before the handover,
   * crossfading linearly: both hold the same audio there (render/engine.py `in_context`). */
  const enterStretched = (made: Layer, stretch: SeamStretch, prepared: StretchedClip, at: number, base: number, entryAt: number): Entered => {
    const clip = made.clip as Clip;
    const handAt = base + stretch.handoverAt;
    const crossAt = handAt - SEAM_FADE;
    clip.source.start(at, prepared.skipSeconds);
    clip.gain.gain.setValueAtTime(1, at);
    clip.gain.gain.setValueAtTime(1, crossAt);
    clip.gain.gain.linearRampToValueAtTime(0, handAt);
    clip.hand.gain.setValueAtTime(0, at);
    clip.hand.gain.setValueAtTime(0, crossAt);
    clip.hand.gain.linearRampToValueAtTime(1, handAt);
    clip.until = handAt + 0.02;
    stopSource(clip.source, clip.until);
    made.source.start(crossAt, stretch.handoverSourceAt - SEAM_FADE);
    const ramp = entryRamp(stretch, entryAt);
    return {
      at,
      startedAt: handAt,
      offset: stretch.handoverSourceAt,
      entering: { until: handAt, position: (now) => stretch.sourceFrom + rampSourceSeconds(ramp, now - at) },
    };
  };

  /** Why a rendered clip cannot be played into this song from here, or null: the clip's own
   * checks (renderedSeam.ts) and whether its joins are still ahead of the clock. */
  const renderedRefusal = (rendered: RenderedClip, from: Current, made: Layer, to: AudioBuffer, now: number): string | null => {
    const problem = renderedProblem(rendered, from.source.buffer as AudioBuffer, to, { a: from.level, b: made.level }, context.sampleRate);
    if (problem) return problem;
    const joins = renderedJoins(origin(from), rendered);
    if (!(joins.clipAt > now + START_LEAD)) return 'it was ready too late to start on time';
    if (from.entering && joins.clipAt < from.entering.until) return 'it starts before the current song has handed over from its own entry';
    if (!(joins.clipAt < endsAt(from))) return 'it starts after the current song has ended';
    return null;
  };

  /** Native A, the clip, native B, each join a linear crossfade on whole samples from A's origin
   * (render/engine.py `in_context`). The clip carries both songs' levels, so it bypasses B's
   * fader and level; native A and native B keep theirs, which the clip was rendered at. */
  const playRendered = (from: Current, made: Layer, rendered: RenderedClip, out: AudioNode): Entered => {
    const rate = rendered.sampleRate;
    const joins = renderedJoins(origin(from), rendered);
    const audio = context.createBuffer(rendered.channels.length, rendered.channels[0].length, rate);
    rendered.channels.forEach((channel, index) => audio.copyToChannel(channel as Float32Array<ArrayBuffer>, index));
    const source = context.createBufferSource();
    source.buffer = audio;
    const gain = context.createGain();
    // a song played through its move chain is turned by the crossover's all-pass; the clip is too
    const phase = from.moves ? makePhaseMatch(context) : null;
    source.connect(phase?.input ?? gain);
    phase?.output.connect(gain);
    gain.connect(out);
    source.onended = () => {
      source.disconnect();
      phase?.dispose();
      gain.disconnect();
    };
    made.rendered = { source, gain, until: joins.clipEndAt + 0.02 };
    // A at 1 on the join's first sample and 0 on its last; the clip the other way round
    from.gain.gain.setValueAtTime(1, joins.clipAt);
    from.gain.gain.linearRampToValueAtTime(0, joins.clipAt + joins.ramp);
    stopAt(from, joins.aStopAt);
    gain.gain.setValueAtTime(0, joins.clipAt);
    gain.gain.linearRampToValueAtTime(1, joins.clipAt + joins.ramp);
    gain.gain.setValueAtTime(1, joins.tailAt);
    gain.gain.linearRampToValueAtTime(0, joins.tailAt + joins.ramp);
    source.start(joins.clipAt);
    stopSource(source, made.rendered.until);
    // native B under the clip's last join, from the sample the join stands for
    made.gain.gain.setValueAtTime(0, joins.tailAt);
    made.gain.gain.linearRampToValueAtTime(1, joins.tailAt + joins.ramp);
    made.source.start(joins.tailAt, joins.bOffset);
    return {
      at: joins.switchAt,
      startedAt: joins.bStartedAt,
      offset: rendered.bEndSample / rate,
      entering: { until: joins.bStartedAt, position: (now) => bSecondAt(rendered, now - joins.clipAt) },
    };
  };

  /** A 3 s equal-power crossfade that ends with the current song, or starts now if that is
   * already too close. */
  const fadeInto = (from: Current, made: Layer, buffer: AudioBuffer, now: number): Entered => {
    const endAt = endsAt(from);
    const at = Math.max(now + START_LEAD, endAt - END_FADE);
    const fadeEnd = at + Math.min(END_FADE, buffer.duration / 2);
    applyPoints(made.gain.gain, fadeInPoints(at, fadeEnd));
    made.source.start(at);
    if (endAt > at) {
      applyPoints(from.gain.gain, fadeOutPoints(at, Math.min(fadeEnd, endAt)));
      stopAt(from, Math.min(fadeEnd, endAt) + 0.02);
    }
    return { at, startedAt: at, offset: 0 };
  };

  /** The level a song plays at: the one it came with when it has one (a cloud song plays at its
   * clip's level), else measured; 1 when none is measured, it fails, or it takes too long. */
  const levelOf = async (buffer: AudioBuffer, withinMs?: number, given?: number): Promise<number> => {
    if (given !== undefined && Number.isFinite(given) && given > 0) return given;
    if (!deps.level) return 1;
    const measured = deps.level(buffer).catch(() => 1);
    if (withinMs === undefined) return measured;
    return Promise.race([measured, new Promise<number>((resolve) => setTimeout(() => resolve(1), withinMs))]);
  };

  /** Prepare the next song and schedule its entrance; a stale generation does nothing. */
  async function plan(nextIndex: number, mine: number, epoch = planEpoch): Promise<void> {
    planning = true;
    // a newer start, or a live merge that changed which song comes next, speaks instead
    const stale = () => mine !== generation || epoch !== planEpoch || disposed || !current || !!planned;
    try {
      const loaded = await deps.load(nextIndex);
      if (stale()) return;
      if (loaded.kind === 'missing') {
        atEnd = true;
        return;
      }
      if (loaded.kind === 'failed') {
        deps.store.set({ notice: 'The next song could not be read or is not on this device, so SelectaDJ will skip it.' });
        return plan(nextIndex + 1, mine, epoch);
      }
      const buffer = loaded.buffer;
      const level = await levelOf(buffer, undefined, loaded.level);
      if (stale() || !current) return;
      let schedule: SeamSchedule | null = null;
      let providerReason: string | undefined;
      // a song removed while it played has no seam of its own in the mix: it ends on the plain fade
      const leftTheMix = current.detached === true;
      if (deps.seam && !leftTheMix) {
        try {
          schedule = await deps.seam({ fromIndex: current.index, from: current.source.buffer as AudioBuffer, toIndex: nextIndex, to: buffer, fromLevel: current.level, toLevel: level });
        } catch (error) {
          providerReason = `the seam could not be prepared: ${(error as Error | null)?.message || 'unknown reason'}`;
        }
        if (stale() || !current) return;
      }
      // planner.song_edits: the playing song's edit, before any time of the transition out is read
      const edit = deps.edits && !leftTheMix ? await askEdit(deps.edits, current, schedule, edited) : null;
      if (stale() || !current) return;
      if (edit && 'refused' in edit) [schedule, providerReason] = [null, edit.refused];
      else if (edit?.map) current.edits = playEdits(context, current, edit.map, edit.leave, context.currentTime) ?? undefined;
      const from = current;
      const now = context.currentTime;
      const base = origin(from);
      const endAt = endsAt(from);
      const seamAt = endAt - SEAM_FADE;
      const made = layer(buffer, nextIndex, level);
      // what A already carried, so a transition taken back by a live merge removes only its own
      const tailsBefore = tails.get(from.source) ?? [];
      let entered: Entered;
      let begins: number | null = null;
      // a clip rendered ahead that cannot play here as made gives way to the live schedule it carries
      if (schedule?.rendered) {
        const refused = renderedRefusal(schedule.rendered, from, made, buffer, now);
        if (refused) {
          providerReason = `the prepared transition could not be used: ${refused}`;
          schedule = schedule.instead ?? null;
        }
      }
      let problem = schedule && !schedule.rendered ? unusable(schedule, from, buffer, now, { moves: canMakeMoves(context), effects: canMakeEffects(context) }) : null;
      let audio: Map<StemLayer, AudioBuffer> | undefined;
      if (schedule?.stems && !problem && seamAt > now + START_LEAD) {
        try {
          audio = stemAudio(context, schedule.stems);
        } catch (error) {
          problem = `the stems could not be loaded into audio: ${(error as Error | null)?.message || 'unknown reason'}`;
        }
      }
      if (schedule?.stretch?.clip && !problem && seamAt > now + START_LEAD) {
        try {
          addClip(made, schedule.stretch.clip);
        } catch (error) {
          problem = `the stretched entry could not be loaded into audio: ${(error as Error | null)?.message || 'unknown reason'}`;
        }
      }
      if (seamAt <= now + START_LEAD) {
        // Decoded too late for the boundary: fade in rather than leave a gap or jump-cut.
        const at = now + START_LEAD;
        applyPoints(made.gain.gain, fadeInPoints(at, at + Math.min(END_FADE, buffer.duration / 2)));
        made.source.start(at);
        entered = { at, startedAt: at, offset: 0 };
        transition = { kind: 'late_fade', implementation: CROSSFADE_IMPLEMENTATION, reason: 'the next song was ready too late for a seam' };
      } else if (schedule?.rendered) {
        entered = playRendered(from, made, schedule.rendered, nextIndex % 2 === 0 ? deps.graph.deckA : deps.graph.deckB);
        begins = renderedJoins(base, schedule.rendered).clipAt;
        transition = { kind: 'seam_schedule', implementation: schedule.rendered.implementation, seamKind: schedule.kind, reason: schedule.reason };
      } else if (schedule && !problem) {
        entered = applySchedule(schedule, from, made, nextIndex % 2 === 0 ? deps.graph.deckA : deps.graph.deckB, audio);
        // A's own moves may begin before B is heard
        begins = base + Math.min(...schedule.events.map((event) => event.at), ...(schedule.stems?.plan.layers.map((part) => part.from) ?? []));
        transition = { kind: 'seam_schedule', implementation: schedule.implementation, seamKind: schedule.kind, reason: schedule.reason };
      } else if (deps.seam) {
        entered = fadeInto(from, made, buffer, now);
        transition = {
          kind: 'fallback_fade',
          implementation: CROSSFADE_IMPLEMENTATION,
          reason: problem ?? providerReason ?? (leftTheMix ? LEFT_THE_MIX : 'no seam was prepared for this transition'),
        };
      } else {
        // Gapless: the 30 ms equal-power crossfade on the exact boundary sample.
        applyPoints(made.gain.gain, fadeInPoints(seamAt, seamAt + SEAM_FADE));
        made.source.start(seamAt);
        applyPoints(from.gain.gain, fadeOutPoints(seamAt, seamAt + SEAM_FADE));
        stopAt(from, seamAt + SEAM_FADE + 0.02);
        entered = { at: seamAt, startedAt: seamAt, offset: 0 };
        transition = { kind: 'boundary', implementation: CROSSFADE_IMPLEMENTATION };
      }
      const added = (tails.get(from.source) ?? []).filter((one) => !tailsBefore.includes(one));
      planned = {
        ...made, layer: made, begins: Math.min(entered.at, begins ?? entered.at), tails: added,
        index: nextIndex, songId: loaded.songId, ...entered, duration: buffer.duration,
        settles: settledAt(entered, base, schedule && !problem && !schedule.rendered ? schedule : null),
      };
    } finally {
      // a plan a live merge dropped leaves `planning` to the one that replaced it
      if (epoch === planEpoch) planning = false;
      // planned (or found the end) on a page whose timers may be asleep: set the next alarm
      if (mine === generation && epoch === planEpoch && !disposed && deps.store.get().phase === 'playing') wakeNext(context.currentTime);
    }
  }

  /** cloud.live_merge: take a planned transition back before any of it is heard. Its song goes,
   * and the playing song is left as the plan found it: the plan's own fader and move points are
   * cancelled from where they began, its echo returns go, and the song's own stops are put back
   * (its end, and those of its own entry's clip, rendered seam or stems). */
  const unplan = () => {
    const was = planned;
    const from = current;
    planned = null;
    if (!was) return;
    silence(was.layer);
    if (!from) return;
    from.gain.gain.cancelScheduledValues(was.begins);
    const moves = from.moves;
    if (moves) {
      for (const param of [moves.low.gain, moves.mid.gain, moves.high.gain, ...[...moves.highpass, ...moves.lowpass].map((node) => node.frequency)]) param.cancelScheduledValues(was.begins);
    }
    for (const made of was.tails) made.dispose();
    const kept = (tails.get(from.source) ?? []).filter((made) => !was.tails.includes(made));
    if (kept.length) tails.set(from.source, kept);
    else tails.delete(from.source);
    stopSong(from, endsAt(from) + 0.05);
    const now = context.currentTime;
    for (const part of [from.clip, from.rendered, ...(from.stems ?? [])]) {
      if (part?.until !== undefined && part.until > now) stopSource(part.source, part.until);
    }
  };

  /** cloud.live_merge (Scheduler.merge). `andTick`: run the tick at once, so the right next song
   * is planned now rather than at the next timer. */
  function mergeOrder(order: readonly SongKey[], before: readonly SongKey[] | undefined, andTick: boolean): MergeOutcome | null {
    if (disposed || !current) return null;
    const place = mergePlace(order, { songId: current.songId, index: current.index, detached: current.detached }, before);
    if (!place) return null;
    current.index = place.index;
    current.detached = place.detached || undefined;
    const came = current.came;
    if (came?.fromSongId !== undefined) {
      const from = mergePlace(order, { songId: came.fromSongId, index: came.fromIndex }, before);
      if (from && !from.detached) came.fromIndex = from.index;
    }
    if (planned && planned.begins <= context.currentTime + START_LEAD) {
      // the transition already sounds: it plays out, then the mix is merged from the song coming in
      pendingOrder = { order, before: pendingOrder ? pendingOrder.before : before };
      return { ...place, kept: true, held: true };
    }
    const nextId = order[place.next];
    let kept = false;
    if (planned) {
      if (planned.songId !== undefined && planned.songId === nextId) {
        planned.index = place.next;
        kept = true;
      } else {
        unplan();
      }
    }
    if (planning) {
      // still loading what was next: dropped, and the right song planned in its place
      planEpoch += 1;
      planning = false;
    }
    if (!kept) atEnd = false;
    if (andTick) tick();
    return { ...place, kept, held: false };
  }

  function tick() {
    if (!current || deps.store.get().phase !== 'playing') return;
    const now = context.currentTime;
    if (planned && now >= planned.at) {
      // noted for clock() only: where in the outgoing song the next one came in
      const came: Came = { fromIndex: current.index, fromSongId: current.songId, fromAt: planned.at - origin(current), fromLength: current.duration, heardAt: planned.at };
      current = {
        came,
        source: planned.source,
        gain: planned.gain,
        moves: planned.moves,
        clip: planned.clip,
        rendered: planned.rendered,
        level: planned.level,
        index: planned.index,
        songId: planned.songId,
        startedAt: planned.startedAt,
        offset: planned.offset,
        duration: planned.duration,
        entering: planned.entering,
        settles: planned.settles,
      };
      planned = null;
      // the mix changed while the transition sounded: merged now, from the song that came in
      const waiting = pendingOrder;
      pendingOrder = null;
      if (waiting) mergeOrder(waiting.order, waiting.before, false);
      // the page reads the new song from here; say so now, not at its next timer
      if (backgroundOn()) deps.store.set({});
    }
    const left = current.duration - songTime();
    const ahead = deps.planAhead?.() === true && songTime() >= PLAN_AHEAD_AFTER;
    if (!planned && !planning && !atEnd && (left < LOAD_NEXT_WITHIN || ahead)) {
      // a song removed while it played is followed by the one that slid into its place
      void plan(current.detached ? current.index : current.index + 1, generation);
    }
    if (!planned && atEnd && now > endsAt(current)) {
      silenceAll();
      stopTimer();
      deps.store.set({ phase: 'idle', notice: '' });
      return;
    }
    wakeNext(now);
  }

  /** Begin a track; `mine` ties every await back to the start that asked. */
  async function begin(index: number, offsetMs: number, playing: boolean, mine: number, clearNotice = true): Promise<void> {
    deps.store.set(clearNotice ? { phase: 'loading', notice: '' } : { phase: 'loading' });
    if (playing) {
      await holding;
      if (mine !== generation || disposed) return;
      const woken = await deps.wake();
      if (mine !== generation || disposed) return;
      if (!woken) {
        deps.store.set({ phase: 'idle', notice: 'Your browser is holding the sound back. Press play to start.' });
        if (backgroundOn()) deps.store.downgradeOutput({ status: 'interrupted' });
        return;
      }
      if (backgroundOn()) deps.store.interruptionOver?.();
    }
    const loaded = await deps.load(index);
    if (mine !== generation || disposed) return;
    if (loaded.kind === 'missing') {
      // reached by skipping songs this device can't play: say so, rather than stop in silence
      deps.store.set(clearNotice
        ? { phase: 'idle', notice: '' }
        : { phase: 'idle', notice: NOTHING_PLAYABLE_NOTICE });
      return;
    }
    if (loaded.kind === 'failed') {
      deps.store.set({ notice: 'That song could not be read or is not on this device, so SelectaDJ skipped it.' });
      return begin(index + 1, 0, playing, mine, false);
    }
    // A pause asked for while loading wins over the start's own wish to play.
    const sounding = playing && !holdWanted;
    if (!sounding) {
      // Hold before scheduling, so not even the start lead can sound before the pause lands.
      await hold();
      if (mine !== generation || disposed) return;
    }
    const buffer = loaded.buffer;
    // Fast-path level lookup (120ms budget) so BS.1770 loudness never stalls note 0 by 2.5s.
    // If measurement finishes after audio starts, ramp the layer gain smoothly in the background.
    const fastLevel = await levelOf(buffer, 120, loaded.level);
    if (mine !== generation || disposed) return;
    const offset = Math.min(Math.max(offsetMs / 1000, 0), Math.max(buffer.duration - 0.05, 0));
    const made = layer(buffer, index, fastLevel);
    const startedAt = context.currentTime + START_LEAD;
    made.gain.gain.setValueAtTime(1, startedAt);
    made.source.start(startedAt, offset);
    current = { ...made, index, songId: loaded.songId, startedAt, offset, duration: buffer.duration, settles: startedAt };
    if (loaded.level === undefined && fastLevel === 1 && deps.level) {
      void levelOf(buffer, FIRST_LEVEL_WAIT_MS, loaded.level).then((measured) => {
        if (mine !== generation || disposed || !current || current.index !== index) return;
        if (Math.abs(measured - 1) > 0.01 && context.state === 'running') {
          const now = context.currentTime;
          made.gain.gain.cancelScheduledValues(now);
          made.gain.gain.setValueAtTime(made.gain.gain.value, now);
          made.gain.gain.linearRampToValueAtTime(measured, now + 0.12);
        }
      });
    }
    atEnd = false;
    holdWanted = false;
    if (sounding) {
      deps.store.set({ phase: 'playing' });
      startTimer();
      tick();
    } else {
      deps.store.set({ phase: 'paused' });
    }
  }

  return {
    async start(index, offsetMs, playing) {
      if (disposed) return;
      generation += 1;
      holdWanted = false;
      // a seek into what the playing song's edit skips plays from the next part it keeps
      const from = current?.index === index ? seekMs(current, offsetMs) : offsetMs;
      silenceAll();
      await begin(index, from, playing, generation);
    },
    merge(order, before) {
      return mergeOrder(order, before, true);
    },
    stop(fadeMs) {
      generation += 1;
      holdWanted = false;
      stopTimer();
      const fade = Math.max(0, fadeMs) / 1000;
      if (fade > 0 && context.state === 'running') {
        // Forget the songs now, not when the fade ends: a device that lost the lease never cuts
        // off mid-note, and never keeps playing under the new speaker (mirrors audioSpeaker.ts).
        const now = context.currentTime;
        for (const made of [...layers]) {
          made.gain.gain.cancelScheduledValues(now);
          made.gain.gain.setValueAtTime(made.gain.gain.value, now);
          made.gain.gain.linearRampToValueAtTime(0, now + fade);
          for (const voice of made.stems ?? []) {
            voice.gain.gain.cancelScheduledValues(now);
            voice.gain.gain.setValueAtTime(voice.gain.gain.value, now);
            voice.gain.gain.linearRampToValueAtTime(0, now + fade);
          }
          const clip = made.rendered?.gain.gain;
          if (clip) {
            clip.cancelScheduledValues(now);
            clip.setValueAtTime(clip.value, now);
            clip.linearRampToValueAtTime(0, now + fade);
          }
          stopAt(made, now + fade + 0.02);
          layers.delete(made);
        }
        current = null;
        planned = null;
        pendingOrder = null;
        atEnd = false;
      } else {
        silenceAll();
      }
      if (deps.store.get().phase !== 'idle') deps.store.set({ phase: 'idle' });
    },
    async pause() {
      if (disposed) return;
      const phase = deps.store.get().phase;
      if (phase === 'loading') {
        holdWanted = true;
        deps.store.set({ phase: 'paused' });
        return;
      }
      if (phase !== 'playing') return;
      const mine = generation;
      // Flip store immediately (0ms visual) and ramp active layers down in 8ms before suspend.
      deps.store.set({ phase: 'paused' });
      if (context.state === 'running') {
        const now = context.currentTime;
        for (const made of layers) {
          made.gain.gain.cancelScheduledValues(now);
          made.gain.gain.setValueAtTime(made.gain.gain.value, now);
          made.gain.gain.linearRampToValueAtTime(0, now + 0.008);
        }
      }
      await hold();
      if (mine !== generation || disposed) return;
    },
    async resume() {
      if (disposed) return;
      const phase = deps.store.get().phase;
      if (phase === 'loading') {
        holdWanted = false;
        return;
      }
      if (phase !== 'paused' || !current) return;
      const mine = generation;
      // Optimistically flip to playing immediately; roll back if wake() fails.
      deps.store.set({ phase: 'playing', notice: '' });
      await holding;
      if (mine !== generation || disposed) return;
      const woken = await deps.wake();
      if (mine !== generation || disposed) return;
      if (woken) {
        if (context.state === 'running') {
          const now = context.currentTime;
          for (const made of layers) {
            made.gain.gain.cancelScheduledValues(now);
            made.gain.gain.setValueAtTime(0, now);
            made.gain.gain.linearRampToValueAtTime(1, now + 0.008);
          }
        }
        if (backgroundOn()) deps.store.interruptionOver?.();
        startTimer();
        tick();
      } else {
        deps.store.set({ phase: 'paused', notice: 'Your browser is holding the sound back. Press play to carry on.' });
        if (backgroundOn()) deps.store.downgradeOutput({ status: 'interrupted' });
      }
    },
    position() {
      if (disposed || !current) return null;
      const phase = deps.store.get().phase;
      if (phase !== 'playing' && phase !== 'paused') return null;
      return {
        index: current.index,
        offsetMs: Math.round(songTime() * 1000),
        paused: phase === 'paused',
        ...(current.songId !== undefined ? { songId: current.songId } : {}),
        ...(current.detached ? { detached: true as const } : {}),
        ...(current.edits ? { heard: heardNow(current, current.edits) } : {}),
      };
    },
    playing() {
      return !disposed && deps.store.get().phase === 'playing';
    },
    lastTransition() {
      return transition ? { ...transition } : null;
    },
    clock() {
      if (disposed || !current) return null;
      const base = origin(current);
      const came = current.came;
      return {
        length: current.duration,
        next: planned ? { index: planned.index, at: planned.at - base, length: planned.duration } : null,
        entered: came ? { fromIndex: came.fromIndex, fromAt: came.fromAt, fromLength: came.fromLength, heard: Math.max(0, context.currentTime - came.heardAt) } : null,
      };
    },
    dispose() {
      if (disposed) return;
      generation += 1;
      stopTimer();
      silenceAll();
      disposed = true;
      try {
        deps.seam?.dispose?.();
      } catch {
        // Resource cleanup must not prevent the audio graph from being released.
      }
    },
  };
}
