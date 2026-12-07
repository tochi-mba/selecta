/** The seam script, ported to the browser tier (ADR-0459, BF-0459-04).
 *
 * The Python engine describes a transition as data (`src/selecta/render/script.py`
 * TransitionScript) and a recipe per move builds one (`src/selecta/planner_core/recipes/blend.py`,
 * `exits.py`). This module ports those recipes' semantics onto the bounded ahead-of-time
 * SeamSchedule the browser scheduler plays:
 *  - bass_swap_blend: equal-power gains over 65 percent of the overlap at each end, and one low
 *    end at a time, traded on a bar line near the middle across one beat (`_low_curves`);
 *  - filter_sweep: the same bass trade, A's highpass sweeping 30 Hz to 2 kHz and B's lowpass
 *    300 Hz to 20 kHz across the overlap, gains over 35 percent of it;
 *  - cut_on_one: a declicked cut (8 ms) on the downbeat;
 *  - echo_out: A's last beat sent into an in-time echo whose repeats ring on past A's fader as B
 *    lands, and reverb_wash: A's last two beats into a room as A fades over one beat
 *    (`exits.py`, with the returns of seamEffects.ts). Both need only A's beat, as in local mode;
 *  - blend: the plain equal-power beatmatched blend of seams.ts;
 *  - tempo_ramp: a short (4-bar) bass-trading overlap with B stretched to A's tempo, then eased
 *    back over 32 beats (planner_core/recipes/blend.py RAMP_LONG_BEATS). Local mode also drifts A toward the
 *    two songs' geometric mean; the browser keeps A native, as for every stretched seam below;
 *  - drop_swap, hp_tension_cut: a breath or a low-end sweep into a declicked cut on the one;
 *  - vinyl_brake: A's speed and pitch fall together over its last two beats (rate events, the
 *    curve of `dsp.vinyl_brake`) under a closing low-pass, then a cut on the one;
 *  - loop_roll_build: the live engine cannot repeat the playing song, so it plays hp_tension_cut and
 *    records that on `degraded`; only a clip made ahead plays the real roll;
 *  - auto: SelectaDJ picks, in local mode's preference order (chooseMove), and says why.
 * Exits sit on an 8-bar phrase line of A's grid unless the seam names a bar, as local mode
 * leaves on a cue rather than wherever the song happens to end.
 *
 * What the browser cannot do honestly is degraded to a documented fallback and recorded on the
 * schedule's `degraded` list, never silently swapped:
 *  - tempo_ramp needs the pitch-preserving stretch (stretch.ts, time_stretch in the roster) -> a fade;
 *  - echo_out and reverb_wash need the echo and wash returns (seamEffects.ts) -> a fade;
 *  - delay_throw needs vocal timing and stems (Tier 3, unsupported) -> a fade;
 *  - a beatmatched blend between songs whose tempos differ needs a stretch. With time_stretch
 *    ready, B enters as a clip stretched to A's tempo without changing its pitch, plays in time
 *    for the whole overlap and eases back to its own tempo over 16 beats (planner_core/recipes/timing.py
 *    beat_lock), then hands over to native B. Local mode splits gaps over 3 percent across both
 *    songs at their geometric mean; the browser stretches B alone to A's tempo for every gap up to
 *    the 8 percent limit, because stretching A would mean swapping the song already playing for
 *    a clip mid-play. Without the stretch (or beyond 8 percent) the overlap is shortened until the
 *    beats drift by at most an eighth of a beat, or becomes a fade;
 *  - EQ and filter moves need the move chain (seamMoves.ts) -> the plain blend without them;
 *  - low or ambiguous tempo confidence, or no beatmatch capability -> a fade (seams.ts rule).
 * The 30 s `leave_after` settle rule and the 32 s window bound of seams.ts (MAX_WINDOW_SECONDS) hold
 * for every move.
 */

import { fadeInPoints, fadeOutPoints } from './crossfade';
import { currentMoveTaste } from '../cloud/accountTaste';
import { SEAM_EFFECTS_IMPLEMENTATION, type EchoSpec, type WashSpec } from './seamEffects';
import { brakeSpeed, SEAM_MOVES_IMPLEMENTATION } from './seamMoves';
import { stretchRefusal } from './stretchLimits';
import {
  confident,
  fadeSchedule,
  firstBeatAtOrAfter,
  gainEvents,
  LEAVE_AFTER_SECONDS,
  MAX_WINDOW_SECONDS,
  SCHEDULE_CURVE_STEPS,
  SEAMS_IMPLEMENTATION,
  type SeamDegrade,
  type SeamEvent,
  type SeamSchedule,
  type SeamStretch,
  type TrackTiming,
} from './seams';

export const SEAM_SCRIPT_IMPLEMENTATION = 'browser-seam-script-v1';
export const BEATS_PER_BAR = 4;
/** `_FADE_SHARE` in src/selecta/planner_core/recipes/blend.py. */
export const BLEND_FADE_SHARE = 0.65;
/** filter_sweep's gain share of the overlap. */
const SWEEP_FADE_SHARE = 0.35;
/** `_DECLICK` in src/selecta/planner_core/recipes/exits.py. */
export const CUT_DECLICK_SECONDS = 0.008;
/** Without a stretch the two beat grids drift apart; an overlap may drift at most this much. */
const MAX_DRIFT_BEATS = 0.125;
/** A default exit leaves this much of A after the overlap ends. */
const TAIL_GUARD_SECONDS = 2;
/** An overlap ends at least this long before A's own end. */
const SEAM_ROOM_GUARD_SECONDS = 0.5;
const BAR_CHOICES = [32, 16, 8, 4, 2, 1];

/** Every move a recipe can name (src/selecta/styles/__init__.py all_recipes), plus 'blend'. */
export type SeamMove =
  | 'auto' | 'blend' | 'bass_swap_blend' | 'filter_sweep' | 'tempo_ramp'
  | 'cut_on_one' | 'echo_out' | 'reverb_wash' | 'delay_throw'
  | 'drop_swap' | 'hp_tension_cut' | 'vinyl_brake' | 'loop_roll_build';

/** What the device can do, from its capability record; a reason whenever it cannot. */
export type Ability = { ok: true } | { ok: false; reason: string };
export type SeamAbilities = {
  beatmatch: Ability;
  eqFilters: Ability;
  stretch: Ability;
  stems: Ability;
  echo: Ability;
};

/** The earlier moves a seam is chosen with, newest last: the technique ledger's window
 * (`RECENT_WINDOW` in src/selecta/planner_core/techniques.py, `hosted_context.RECENT_MOVES`), so
 * the browser's own choice, the device studio and the cloud studio all look as far back as the
 * server does. */
export const RECENT_MOVES = 12;

export interface ScriptRequest {
  a: TrackTiming;
  b: TrackTiming;
  /** The move from the mix's seam settings; 'blend' when none is named. */
  move?: string | null;
  bars?: number | null;
  /** Bars into A where the overlap starts, and into B where it enters (the seam settings). */
  exitBar?: number | null;
  entryBar?: number | null;
  /** The same two points in seconds on each song's own beat grid (the account's planner,
   * cloud/accountSeams.ts). They win over the bars. */
  exitSeconds?: number | null;
  entrySeconds?: number | null;
  abilities: SeamAbilities;
  leaveAfterSeconds?: number;
  /** The moves this account has on (the `move.*` flags); 'auto' picks only among these, and a
   * named move that is off is picked for instead. Every move when absent. */
  allowed?: readonly string[];
  /** Per-account learned move multipliers (`move -> factor around 1.0`) from SeamMemory. */
  taste?: Readonly<Record<string, number>>;
  /** Counts of moves already used earlier in this mix, for DJ variety. */
  usedMoves?: Readonly<Record<string, number>>;
  /** Ordered list of the most recent moves used earlier in this mix, for back-to-back cooldown,
   * at most `RECENT_MOVES` of them. */
  recentMoves?: readonly string[];
  /** cloud.phase_lock: an unstretched overlap may drift this many milliseconds, not an eighth of a
   * beat (about 59 ms at 128 BPM, well into a flam). */
  phaseLimitMs?: number;
  /** cloud.phase_lock: two tempos an octave apart play on one pulse (`foldTimings`). */
  foldTempo?: boolean;
}

/** Half/double time: tempos an octave apart within this share play on the slower song's pulse. */
const FOLD_TOLERANCE = 0.03;
/** Tempos this close are one pulse, whatever octave either song's estimate doubts. */
const SAME_PULSE = 0.08;

const sure = (track: TrackTiming): TrackTiming => (track.tempo.ambiguous ? { ...track, tempo: { ...track.tempo, ambiguous: false } } : track);

/** The faster song counted at half time: every other beat is its beat. */
function halved(track: TrackTiming): TrackTiming {
  return { ...track, beats: track.beats.filter((_beat, index) => index % 2 === 0), tempo: { ...track.tempo, bpm: track.tempo.bpm / 2, ambiguous: false } };
}

/** Two songs' timings on one pulse: an exact 2:1 within FOLD_TOLERANCE plays on the slower song's
 * beat ("one bar of the half-time song is two bars of the other"), and a song whose own octave is in
 * doubt is not refused a beatmatch with a song at its very tempo. */
export function foldTimings(a: TrackTiming, b: TrackTiming): { a: TrackTiming; b: TrackTiming; folded: 'a' | 'b' | null } {
  if (!(a.tempo.bpm > 0) || !(b.tempo.bpm > 0)) return { a, b, folded: null };
  const ratio = a.tempo.bpm / b.tempo.bpm;
  const octave = Math.round(Math.log2(ratio));
  if (octave === 0) return Math.abs(ratio - 1) <= SAME_PULSE ? { a: sure(a), b: sure(b), folded: null } : { a, b, folded: null };
  if (Math.abs(octave) !== 1 || Math.abs(ratio / 2 ** octave - 1) > FOLD_TOLERANCE) return { a, b, folded: null };
  return octave === 1 ? { a: halved(a), b: sure(b), folded: 'a' } : { a: sure(a), b: halved(b), folded: 'b' };
}

const DEFAULT_BARS: Record<string, number> = { bass_swap_blend: 16, filter_sweep: 8, blend: 4, tempo_ramp: 4 };
const NEEDS: Partial<Record<SeamMove, { ability: keyof SeamAbilities; wanted: string }>> = {
  tempo_ramp: { ability: 'stretch', wanted: 'stretch' },
  echo_out: { ability: 'echo', wanted: 'echo' },
  reverb_wash: { ability: 'echo', wanted: 'wash' },
  drop_swap: { ability: 'echo', wanted: 'wash' },
  hp_tension_cut: { ability: 'eqFilters', wanted: 'eq' },
  vinyl_brake: { ability: 'eqFilters', wanted: 'eq' },
  loop_roll_build: { ability: 'eqFilters', wanted: 'eq' },
  delay_throw: { ability: 'stems', wanted: 'stems' },
};

function known(move: string | null | undefined): SeamMove | null {
  const name = move || 'blend';
  return ['auto', 'blend', 'bass_swap_blend', 'filter_sweep', 'tempo_ramp', 'cut_on_one', 'echo_out', 'reverb_wash', 'delay_throw', 'drop_swap', 'hp_tension_cut', 'vinyl_brake', 'loop_roll_build']
    .includes(name) ? name as SeamMove : null;
}

function beatAtBar(timing: TrackTiming, bar: number | null | undefined): number | null {
  if (bar === null || bar === undefined || !(bar >= 0)) return null;
  return timing.beats[Math.round(bar) * BEATS_PER_BAR] ?? null;
}

function withDegrades(schedule: SeamSchedule, style: string, degraded: SeamDegrade[]): SeamSchedule {
  return {
    ...schedule,
    implementation: `${schedule.implementation}+${SEAM_SCRIPT_IMPLEMENTATION}`,
    style,
    ...(degraded.length ? { degraded } : {}),
  };
}

/** The largest bar count that fits the window bound and the no-stretch drift bound: an eighth of a
 * beat, or `limitMs` milliseconds when given (cloud.phase_lock). */
export function barsThatFit(wanted: number, beatSeconds: number, tempoGap: number, roomSeconds = MAX_WINDOW_SECONDS, limitMs?: number): number {
  const byWindow = Math.min(MAX_WINDOW_SECONDS, roomSeconds) / (BEATS_PER_BAR * beatSeconds);
  const byDrift = !(tempoGap > 0) ? Infinity : limitMs !== undefined
    ? limitMs / 1000 / (BEATS_PER_BAR * beatSeconds * tempoGap)
    : MAX_DRIFT_BEATS / (BEATS_PER_BAR * tempoGap);
  const limit = Math.min(wanted, byWindow, byDrift);
  return BAR_CHOICES.find((bars) => bars <= limit) ?? 0;
}

/** Local mode's universal fallback and its tempo-free moves need only A's beat: B lands on its
 * chosen entry, on its own beat when that is known. */
const TEMPO_FREE: readonly SeamMove[] = ['cut_on_one', 'echo_out', 'reverb_wash', 'drop_swap', 'hp_tension_cut', 'vinyl_brake', 'loop_roll_build'];
/** The vinyl brake's length in A's beats (exits.py, without move shaping) and how many straight
 * pieces its speed curve is drawn with live. */
export const BRAKE_BEATS = 2;
const BRAKE_STEPS = 16;
export const LOOP_ROLL_LIVE_REASON = 'this device cannot repeat a song while it plays, so the loop roll plays as a filter drop';
/** No family in local mode gets an overlap shorter than this: every rated 4-bar one was disliked. */
export const AUTO_MIN_BARS = 8;
/** Below this tempo gap the grids barely drift, so nothing is stretched. */
const MIN_STRETCH_GAP = 0.0005;
/** After the overlap, stretched B eases back to its own tempo over this many of its beats
 * (planner_core/recipes/timing.py RAMP_BEATS), or SETTLE_BEATS when the gap is within SETTLED_GAP. */
const STRETCH_RAMP_BEATS = 16;
const SETTLED_GAP = 0.002;
const SETTLE_BEATS = 8;
/** tempo_ramp's longer ease (planner_core/recipes/blend.py RAMP_LONG_BEATS). */
const TEMPO_RAMP_BEATS = 32;
/** Native B must still have this much audio left after the handover. */
const HANDOVER_ROOM_SECONDS = 1;
/** Exits sit on a phrase line of the beat grid, this many bars apart. */
export const PHRASE_BARS = 8;
/** `_next_vocal_room_beats` with vocals unknown (the browser has none) is half a beat, halved. */
const VOCAL_ROOM = 0.25;

/** The echo_out tail of src/selecta/planner_core/recipes/exits.py `_tail_echo`, with vocals unknown. */
export function echoFor(beat: number): EchoSpec {
  return { delaySeconds: beat, feedback: 0.22 + 0.28 * VOCAL_ROOM, wet: 0.16 + 0.24 * VOCAL_ROOM, returnHighpassHz: 300, dampLowpassHz: 6000 };
}

/** The reverb_wash room of exits.py, with vocals unknown. */
export function washFor(): WashSpec {
  return { wet: 0.18 + 0.18 * VOCAL_ROOM, decaySeconds: 1.2 + 0.8 * VOCAL_ROOM, damping: 0.45, returnHighpassHz: 350 };
}

/** The latest phrase line of A's grid where a seam of `window` seconds still fits before the
 * tail guard, never before the settle rule; the plain end-of-song point when A has no grid. */
export function phraseExit(a: TrackTiming, window: number, leaveAfter: number): number {
  const latest = a.durationSeconds - window - TAIL_GUARD_SECONDS;
  const fallback = Math.max(leaveAfter, latest);
  if (!a.beats.length || !confident(a)) return fallback;
  let best: number | null = null;
  for (let index = 0; index < a.beats.length; index += PHRASE_BARS * BEATS_PER_BAR) {
    const time = a.beats[index];
    if (time >= leaveAfter && time <= latest) best = time;
  }
  return best ?? fallback;
}

const percent = (gap: number) => (gap * 100).toFixed(1);

type Choice = { move: SeamMove; bars?: number; why: string } | { fade: string; wanted: string };

type MoveFamily = 'blend' | 'energy' | 'tail' | 'cut';

const MOVE_FAMILY: Partial<Record<SeamMove, MoveFamily>> = {
  bass_swap_blend: 'blend',
  filter_sweep: 'blend',
  blend: 'blend',
  tempo_ramp: 'blend',
  hp_tension_cut: 'energy',
  drop_swap: 'energy',
  loop_roll_build: 'energy',
  echo_out: 'tail',
  reverb_wash: 'tail',
  vinyl_brake: 'tail',
  delay_throw: 'tail',
  cut_on_one: 'cut',
};

/** Mix-wide DJ variety multiplier: avoids repeating the same move back-to-back, decays overused
 * moves, and balances across move families (blend, energy, tail) as a set progresses. */
function varietyFactor(
  move: SeamMove,
  usedMoves?: Readonly<Record<string, number>>,
  recentMoves?: readonly string[],
): number {
  const used = usedMoves ?? {};
  const recent = recentMoves ?? [];
  const totalUsed = Object.values(used).reduce((sum, n) => sum + n, 0) || recent.length;
  if (totalUsed === 0) return 1.0;
  let mult = 1.0;
  const prior = used[move] ?? 0;
  if (prior > 0) mult /= 1 + 0.35 * prior;
  if (recent.length > 0 && recent[recent.length - 1] === move) {
    mult *= 0.52;
  } else if (recent.slice(-3, -1).includes(move)) {
    mult *= 0.78;
  }
  const family = MOVE_FAMILY[move];
  if (family && totalUsed >= 2) {
    let familyCount = 0;
    if (Object.keys(used).length > 0) {
      for (const [name, count] of Object.entries(used)) {
        if (MOVE_FAMILY[name as SeamMove] === family) familyCount += count;
      }
    } else {
      for (const name of recent) {
        if (MOVE_FAMILY[name as SeamMove] === family) familyCount += 1;
      }
    }
    if (familyCount >= 2) mult *= 0.75;
    else if (familyCount === 0 && move !== 'cut_on_one') mult *= 1.18;
  }
  return mult;
}

/** What SelectaDJ plays when the seam asks it to pick: weighs musical fit, learned account taste,
 * and mix-wide variety (recent moves and family balance) across every move this device can play
 * and this account has on. */
export function chooseMove(request: ScriptRequest, room: number): Choice {
  const { a, b, abilities } = request;
  const may = (move: SeamMove) => !request.allowed || request.allowed.includes(move);
  const taste = request.taste ?? currentMoveTaste();
  const factor = (move: SeamMove) => (taste[move] ?? 1.0) * varietyFactor(move, request.usedMoves, request.recentMoves);
  const hasHistory = Boolean(
    (request.recentMoves && request.recentMoves.length > 0)
    || (request.usedMoves && Object.keys(request.usedMoves).length > 0),
  );
  if (!abilities.beatmatch.ok) return { fade: abilities.beatmatch.reason, wanted: 'beatmatch' };
  if (!confident(a)) {
    // local mode still plays a tempo-free move when it can't lock the beat; a room forgives an
    // unsure beat where an echo would repeat off it
    const unsure = 'The first song’s beat isn’t clear enough to blend or echo in time';
    if (abilities.echo.ok && may('reverb_wash')) return { move: 'reverb_wash', why: `${unsure}, so it washes out into a room as the next song arrives.` };
    if (may('cut_on_one')) return { move: 'cut_on_one', why: `${unsure}, so it cuts across to the next song.` };
    return { fade: a.tempo.ambiguous ? 'its tempo is half/double-time ambiguous on the outgoing song' : 'its tempo confidence is low on the outgoing song', wanted: 'beatmatch' };
  }
  const tempoFree = (why: string): Choice => {
    const options: { score: number; choice: Choice }[] = [];
    if (abilities.echo.ok && may('echo_out')) {
      options.push({ score: 1.0 * factor('echo_out'), choice: { move: 'echo_out', why: `${why}, so the last beat echoes out as the next song lands.` } });
    }
    if (abilities.eqFilters.ok && may('hp_tension_cut')) {
      options.push({ score: 0.96 * factor('hp_tension_cut'), choice: { move: 'hp_tension_cut', why: `${why}, so the low end sweeps away into a clean drop on beat one.` } });
    }
    if (abilities.echo.ok && may('drop_swap')) {
      options.push({ score: 0.94 * factor('drop_swap'), choice: { move: 'drop_swap', why: `${why}, so it rides to the phrase line with a breath and slams into the next drop.` } });
    }
    if (abilities.echo.ok && may('reverb_wash')) {
      options.push({ score: 0.92 * factor('reverb_wash'), choice: { move: 'reverb_wash', why: `${why}, so it washes out into a room as the next song lands.` } });
    }
    if (may('cut_on_one')) {
      options.push({ score: 0.85 * factor('cut_on_one'), choice: { move: 'cut_on_one', why: `${why}, so it cuts on the beat.` } });
    }
    if (options.length > 0) {
      options.sort((one, other) => other.score - one.score);
      return options[0].choice;
    }
    return { fade: `${why}, and no tempo-free move is on`, wanted: 'auto' };
  };
  if (!confident(b)) return tempoFree('The next song’s beat isn’t clear enough to blend in time');
  const beat = 60 / a.tempo.bpm;
  const gap = Math.abs(a.tempo.bpm / b.tempo.bpm - 1);
  const canStretch = stretchable(request);
  const stretched = canStretch && gap >= MIN_STRETCH_GAP;
  const bars = barsThatFit(16, beat, canStretch ? 0 : gap, room, request.phaseLimitMs);
  if (bars >= AUTO_MIN_BARS) {
    const sweepBars = Math.min(bars, 8);
    const lead = gap < MIN_STRETCH_GAP
      ? 'The tempos match, so'
      : stretched
        ? `The tempos are ${percent(gap)} percent apart, so the next song is stretched to match without changing its pitch, and`
        : `The tempos are ${percent(gap)} percent apart, so`;
    const eqOptions: { score: number; choice: Choice }[] = [];
    if (abilities.eqFilters.ok && may('bass_swap_blend')) {
      eqOptions.push({ score: 1.0 * factor('bass_swap_blend'), choice: { move: 'bass_swap_blend', bars, why: `${lead} both play in time for ${bars} bars and trade the bass on a bar line.` } });
    }
    if (abilities.eqFilters.ok && may('filter_sweep')) {
      eqOptions.push({ score: 0.94 * factor('filter_sweep'), choice: { move: 'filter_sweep', bars: sweepBars, why: `${lead} the first song filters away as the next opens up over ${sweepBars} bars.` } });
    }
    // Once a mix has established its groove, unlock creative energy and tail moves on beatmatched
    // pairs too so a long set doesn't repeat blends back-to-back.
    if (hasHistory) {
      if (abilities.eqFilters.ok && may('hp_tension_cut')) {
        eqOptions.push({ score: 0.84 * factor('hp_tension_cut'), choice: { move: 'hp_tension_cut', why: `${lead} the low end sweeps away for tension before snapping the next song in on beat one.` } });
      }
      if (abilities.echo.ok && may('drop_swap')) {
        eqOptions.push({ score: 0.82 * factor('drop_swap'), choice: { move: 'drop_swap', why: `${lead} it rides to the phrase line with a quick breath and slams into the next drop.` } });
      }
      if (abilities.echo.ok && may('echo_out')) {
        eqOptions.push({ score: 0.78 * factor('echo_out'), choice: { move: 'echo_out', why: `${lead} the last beat echoes out cleanly as the next song lands under the tail.` } });
      }
      if (abilities.echo.ok && may('reverb_wash')) {
        eqOptions.push({ score: 0.74 * factor('reverb_wash'), choice: { move: 'reverb_wash', why: `${lead} the outgoing track dissolves into reverb as the next song arrives.` } });
      }
    }
    if (eqOptions.length > 0) {
      eqOptions.sort((one, other) => other.score - one.score);
      return eqOptions[0].choice;
    }
    return { move: 'blend', bars, why: `${lead} both play in time for ${bars} bars.` };
  }
  const tooFar = barsThatFit(16, beat, canStretch ? 0 : gap, MAX_WINDOW_SECONDS, request.phaseLimitMs) < AUTO_MIN_BARS;
  return tempoFree(!tooFar
    ? 'There isn’t room left in the song for a long blend'
    : abilities.stretch.ok
      ? `The tempos are ${percent(gap)} percent apart, more than the 8 percent this browser can stretch`
      : `The tempos are ${percent(gap)} percent apart and this browser can’t stretch them`);
}

/** Whether B may be stretched to A's tempo on this device: the roster has the stretch, and the
 * tempo ratio sits inside its 8 percent limit. */
function stretchable(request: ScriptRequest): boolean {
  return request.abilities.stretch.ok && stretchRefusal(request.a.tempo.bpm / request.b.tempo.bpm, 0) === null;
}

/** B's stretched entry for an overlap from `start` to `end` that B enters at `entry`: held at
 * A's tempo through the overlap, eased back over `rampBeats` of B's own beats, then handed to
 * native B. Null when B's window is past the stretch limits or B ends before the handover. */
function entryStretch(a: TrackTiming, b: TrackTiming, start: number, end: number, entry: number, rampBeats: number): SeamStretch | null {
  const ratio = a.tempo.bpm / b.tempo.bpm;
  const beatB = 60 / b.tempo.bpm;
  const hold = end - start;
  // the ease is linear in output time, so B covers rampBeats of its beats at the mean ratio
  const rampSeconds = (2 * rampBeats * beatB) / (ratio + 1);
  const inputSeconds = ratio * hold + rampBeats * beatB;
  const handoverSourceAt = entry + inputSeconds;
  if (stretchRefusal(ratio, inputSeconds) || handoverSourceAt > b.durationSeconds - HANDOVER_ROOM_SECONDS) return null;
  return { ratio, holdUntil: end, rampUntil: end + rampSeconds, sourceFrom: entry, inputSeconds, handoverAt: end + rampSeconds, handoverSourceAt };
}

/** Build the schedule for the seam from A into B, playing the asked-for move as far as this
 * device honestly can. Times are on A's own timeline, as the scheduler expects. */
export function scriptSeam(asked: ScriptRequest): SeamSchedule {
  // cloud.phase_lock: an octave apart is one pulse, and an octave doubt is no reason to refuse
  const request = asked.foldTempo ? { ...asked, ...pick(foldTimings(asked.a, asked.b)) } : asked;
  const { a, b, abilities } = request;
  const degraded: SeamDegrade[] = [];
  const leaveAfter = Math.max(request.leaveAfterSeconds ?? LEAVE_AFTER_SECONDS, LEAVE_AFTER_SECONDS);
  let move = known(request.move);
  if (!move) {
    degraded.push({ wanted: String(request.move), instead: 'blend', reason: 'SelectaDJ in the browser does not know this move' });
    move = 'blend';
  }
  if (move === 'loop_roll_build') {
    // the live engine cannot repeat the playing song's last bar (exits.py loop_roll_build); what it
    // can play is the sweep and the cut, which is the filter drop, so it plays and says that
    // (engine audit D12). A clip made ahead plays the real loop roll.
    degraded.push({ wanted: 'loop_roll_build', instead: 'hp_tension_cut', reason: LOOP_ROLL_LIVE_REASON });
    move = 'hp_tension_cut';
  }
  if (move !== 'auto' && move !== 'blend' && request.allowed && !request.allowed.includes(move)) {
    degraded.push({ wanted: move, instead: 'auto', reason: 'that move is off for this account' });
    move = 'auto';
  }
  const entryWanted = request.entrySeconds ?? beatAtBar(b, request.entryBar) ?? 0;
  const exitAsked = request.exitSeconds ?? beatAtBar(a, request.exitBar);
  const exitWanted = (window: number) => Math.max(exitAsked ?? phraseExit(a, window, leaveAfter), leaveAfter);
  const fade = (at: number, wanted: string, reason: string) => {
    degraded.push({ wanted, instead: 'fade', reason });
    return withDegrades(fadeSchedule(at, entryWanted, `no ${move}: ${reason}`), move as string, degraded);
  };
  const roomAfter = (beat: number) => a.durationSeconds - Math.max(exitAsked ?? leaveAfter, leaveAfter) - beat - SEAM_ROOM_GUARD_SECONDS;

  let why: string | undefined;
  let bars = request.bars ?? null;
  if (move === 'auto') {
    const beat = a.tempo.bpm > 0 ? 60 / a.tempo.bpm : 0.5;
    const picked = chooseMove(request, roomAfter(beat));
    if ('fade' in picked) return fade(exitWanted(3), picked.wanted, picked.fade);
    move = picked.move;
    why = picked.why;
    bars = picked.bars ?? bars;
  }
  const done = (schedule: SeamSchedule): SeamSchedule => (why ? { ...schedule, why } : schedule);

  const needs = NEEDS[move];
  if (needs) {
    const ability = abilities[needs.ability] ?? { ok: false as const, reason: `this device can't do ${needs.wanted}` };
    if (!ability.ok) return fade(exitWanted(3), needs.wanted, ability.reason);
  }
  if (!abilities.beatmatch.ok) return fade(exitWanted(3), 'beatmatch', abilities.beatmatch.reason);
  const unsure = (track: TrackTiming, side: string) => `${track.tempo.ambiguous ? 'its tempo is half/double-time ambiguous' : 'its tempo confidence is low'} on ${side}`;
  const aSure = confident(a);
  // a wash or a cut can land without a sure beat (not on it); everything else needs one
  if (!aSure && move !== 'reverb_wash' && move !== 'cut_on_one') return fade(exitWanted(3), 'beatmatch', unsure(a, 'the outgoing song'));
  const beat = aSure ? 60 / a.tempo.bpm : Math.min(1, Math.max(0.3, a.tempo.bpm > 0 ? 60 / a.tempo.bpm : 0.5));

  if (TEMPO_FREE.includes(move)) {
    const exitAt = exitWanted(move === 'reverb_wash' ? beat : 0);
    const cut = aSure ? firstBeatAtOrAfter(a.beats, exitAt) : exitAt;
    const entry = confident(b) ? firstBeatAtOrAfter(b.beats, entryWanted) ?? entryWanted : entryWanted;
    if (cut === null) return fade(exitWanted(3), 'beatmatch', 'no usable beat near the seam');
    if (move === 'cut_on_one') {
      const d = CUT_DECLICK_SECONDS;
      const events: SeamEvent[] = [
        { deck: 'b', kind: 'start', at: cut - d, sourceAt: Math.max(0, entry - d) },
        { deck: 'a', kind: 'gain', at: cut - d * 0.25, value: 1 },
        { deck: 'a', kind: 'gain', at: cut + d, value: 0 },
        { deck: 'b', kind: 'gain', at: cut - d, value: 0 },
        { deck: 'b', kind: 'gain', at: cut - d * 0.25, value: 1 },
        { deck: 'a', kind: 'stop', at: cut + d + 1e-6 },
      ];
      return done(finish(events, cut - d, d * 1.25, move, degraded, false));
    }
    if (move === 'echo_out') {
      // A's last beat rings on in time while B lands under it; there is no gap
      const sendFrom = cut - beat;
      const events: SeamEvent[] = [
        { deck: 'b', kind: 'start', at: cut, sourceAt: entry },
        { deck: 'a', kind: 'gain', at: cut - 0.005, value: 1 },
        { deck: 'a', kind: 'gain', at: cut + 0.02, value: 0 },
        ...gainEvents('b', fadeInPoints(cut, cut + 0.02, 8)),
        { deck: 'a', kind: 'send', effect: 'echo', at: sendFrom - 0.02, value: 0 },
        { deck: 'a', kind: 'send', effect: 'echo', at: sendFrom, value: 1 },
        { deck: 'a', kind: 'send', effect: 'echo', at: cut, value: 1 },
        { deck: 'a', kind: 'send', effect: 'echo', at: cut + 0.02, value: 0 },
        { deck: 'a', kind: 'stop', at: cut + 0.05 },
      ];
      return done({ ...finish(events, cut, 0.02, move, degraded, false, true), effects: { echo: echoFor(beat) } });
    }
    if (move === 'drop_swap') {
      const d = CUT_DECLICK_SECONDS;
      const breathStart = Math.max(0, cut - beat);
      const events: SeamEvent[] = [
        { deck: 'b', kind: 'start', at: cut - d, sourceAt: Math.max(0, entry - d) },
        { deck: 'a', kind: 'gain', at: cut - d * 0.25, value: 1 },
        { deck: 'a', kind: 'gain', at: cut + d, value: 0 },
        { deck: 'b', kind: 'gain', at: cut - d, value: 0 },
        { deck: 'b', kind: 'gain', at: cut - d * 0.25, value: 1 },
        { deck: 'a', kind: 'send', effect: 'wash', at: Math.max(0, breathStart - 0.02), value: 0 },
        { deck: 'a', kind: 'send', effect: 'wash', at: breathStart, value: 1 },
        { deck: 'a', kind: 'send', effect: 'wash', at: cut, value: 1 },
        { deck: 'a', kind: 'send', effect: 'wash', at: cut + 0.02, value: 0 },
        ...(abilities.eqFilters.ok ? [
          { deck: 'a' as const, kind: 'filter' as const, filter: 'highpass' as const, at: breathStart, hz: 70 },
          { deck: 'a' as const, kind: 'filter' as const, filter: 'highpass' as const, at: cut, hz: 420 },
        ] : []),
        { deck: 'a', kind: 'stop', at: cut + 0.05 },
      ];
      return done({ ...finish(events, cut - d, d * 1.25, move, degraded, abilities.eqFilters.ok, true), effects: { wash: { ...washFor(), decaySeconds: 0.85 } } });
    }
    if (move === 'hp_tension_cut') {
      const d = CUT_DECLICK_SECONDS;
      const sweepBars = 2;
      const sweepStart = Math.max(0, cut - beat * BEATS_PER_BAR * sweepBars);
      const events: SeamEvent[] = [
        { deck: 'b', kind: 'start', at: cut - d, sourceAt: Math.max(0, entry - d) },
        { deck: 'a', kind: 'eq', band: 'low', at: sweepStart, value: 1 },
        { deck: 'a', kind: 'eq', band: 'low', at: cut, value: 0.28 },
        { deck: 'a', kind: 'filter', filter: 'highpass', at: sweepStart, hz: 70 },
        { deck: 'a', kind: 'filter', filter: 'highpass', at: cut, hz: 460 },
        { deck: 'a', kind: 'gain', at: cut - d * 0.25, value: 1 },
        { deck: 'a', kind: 'gain', at: cut + d, value: 0 },
        { deck: 'b', kind: 'gain', at: cut - d, value: 0 },
        { deck: 'b', kind: 'gain', at: cut - d * 0.25, value: 1 },
        { deck: 'a', kind: 'stop', at: cut + d + 1e-6 },
      ];
      return done(finish(events, cut - d, d * 1.25, move, degraded, true, false));
    }
    if (move === 'vinyl_brake') {
      // exits.py vinyl_brake as the live engine plays it, the real brake (engine audit D12): over
      // A's last two beats its speed and pitch fall together (seamMoves.ts applyRate, the curve of
      // dsp.vinyl_brake) under a low-pass closing from 14 kHz to 1.2 kHz, then B lands on the one
      const d = CUT_DECLICK_SECONDS;
      const brakeStart = Math.max(0, cut - beat * BRAKE_BEATS);
      const rate: SeamEvent[] = Array.from({ length: BRAKE_STEPS + 1 }, (_, step) => ({
        deck: 'a' as const, kind: 'rate' as const, at: brakeStart + ((cut - brakeStart) * step) / BRAKE_STEPS, value: brakeSpeed(step / BRAKE_STEPS),
      }));
      const events: SeamEvent[] = [
        { deck: 'b', kind: 'start', at: cut - d * 1.5, sourceAt: Math.max(0, entry - d * 1.5) },
        { deck: 'a', kind: 'filter', filter: 'lowpass', at: brakeStart, hz: 14000 },
        { deck: 'a', kind: 'filter', filter: 'lowpass', at: cut, hz: 1200 },
        ...rate,
        { deck: 'a', kind: 'gain', at: cut - d * 2, value: 1 },
        { deck: 'a', kind: 'gain', at: cut + d, value: 0 },
        { deck: 'b', kind: 'gain', at: cut - d * 1.5, value: 0 },
        { deck: 'b', kind: 'gain', at: cut - d * 0.25, value: 1 },
        { deck: 'a', kind: 'stop', at: cut + d + 1e-6 },
      ];
      return done(finish(events, cut - d * 1.5, d * 1.25, move, degraded, true, false));
    }
    // reverb_wash: only A's last two beats go into the room, and A fades over one beat
    const events: SeamEvent[] = [
      { deck: 'b', kind: 'start', at: cut, sourceAt: entry },
      { deck: 'a', kind: 'gain', at: cut - 0.01, value: 1 },
      { deck: 'a', kind: 'gain', at: cut + beat, value: 0 },
      ...gainEvents('b', fadeInPoints(cut, cut + beat / 2, SCHEDULE_CURVE_STEPS)),
      { deck: 'a', kind: 'send', effect: 'wash', at: cut - beat * 2, value: 0 },
      { deck: 'a', kind: 'send', effect: 'wash', at: cut, value: 1 },
      { deck: 'a', kind: 'send', effect: 'wash', at: cut + beat, value: 1 },
      { deck: 'a', kind: 'send', effect: 'wash', at: cut + beat + 0.05, value: 0 },
      { deck: 'a', kind: 'stop', at: cut + beat + 0.05 },
    ];
    return done({ ...finish(events, cut, beat, move, degraded, false, true), effects: { wash: washFor() } });
  }

  if (!confident(b)) return fade(exitWanted(3), 'beatmatch', unsure(b, 'the incoming song'));
  const gap = Math.abs(a.tempo.bpm / b.tempo.bpm - 1);
  const canStretch = stretchable(request);
  const stretched = canStretch && gap >= MIN_STRETCH_GAP;
  const drift = canStretch ? 0 : gap;
  const noStretch = abilities.stretch.ok
    ? 'that is more than the 8 percent this browser can stretch'
    : `this browser can't stretch them to match: ${abilities.stretch.reason}`;

  let style: SeamMove = move;
  if ((style === 'bass_swap_blend' || style === 'filter_sweep' || style === 'tempo_ramp') && !abilities.eqFilters.ok) {
    degraded.push({ wanted: 'eq', instead: 'blend', reason: abilities.eqFilters.reason });
    style = 'blend';
  }
  const wantedBars = Math.max(1, Math.round(bars ?? DEFAULT_BARS[move] ?? DEFAULT_BARS[style] ?? 8));
  // the overlap has to end inside A, after the settle rule and a snap of up to one beat
  const room = roomAfter(beat);
  const limit = request.phaseLimitMs;
  const fitted = barsThatFit(wantedBars, beat, drift, room, limit);
  if (fitted === 0 && barsThatFit(wantedBars, beat, drift, MAX_WINDOW_SECONDS, limit) > 0) {
    return fade(exitWanted(3), 'overlap', 'the song is too short after the 30 s settle rule for a beatmatched overlap');
  }
  if (fitted === 0) {
    return fade(exitWanted(3), 'stretch', `the tempos are ${percent(gap)} percent apart and ${noStretch}`);
  }
  if (fitted < wantedBars) {
    const reason = fitted < barsThatFit(wantedBars, beat, drift, MAX_WINDOW_SECONDS, limit)
      ? 'the song ends too soon after the 30 s settle rule for a longer overlap'
      : fitted < barsThatFit(wantedBars, beat, 0, MAX_WINDOW_SECONDS, limit)
        ? `the tempos are ${percent(gap)} percent apart and ${noStretch}, so a longer overlap would drift off the beat`
        : `a browser seam window is at most ${MAX_WINDOW_SECONDS} s`;
    degraded.push({ wanted: `${wantedBars} bars`, instead: `${fitted} bars`, reason });
  }
  const window = fitted * BEATS_PER_BAR * beat;
  const start = firstBeatAtOrAfter(a.beats, exitWanted(window));
  const entry = firstBeatAtOrAfter(b.beats, entryWanted);
  if (start === null || entry === null) return fade(exitWanted(3), 'beatmatch', 'no usable beat near the seam');
  const end = start + window;
  let stretch: SeamStretch | null = null;
  if (stretched) {
    const rampBeats = move === 'tempo_ramp' ? TEMPO_RAMP_BEATS : gap <= SETTLED_GAP ? SETTLE_BEATS : STRETCH_RAMP_BEATS;
    stretch = entryStretch(a, b, start, end, entry, rampBeats);
    if (!stretch) {
      // script it again as an unstretched seam, so the shortened overlap and its reasons hold
      const reason = 'the next song is too short to ease back to its own tempo after a stretched entry';
      return scriptSeam({ ...request, abilities: { ...abilities, stretch: { ok: false, reason } } });
    }
  }
  const events: SeamEvent[] = [{ deck: 'b', kind: 'start', at: start, sourceAt: entry }];
  if (style === 'blend') {
    events.push(...gainEvents('a', fadeOutPoints(start, end, SCHEDULE_CURVE_STEPS)));
    events.push(...gainEvents('b', fadeInPoints(start, end, SCHEDULE_CURVE_STEPS)));
  } else {
    const share = style === 'filter_sweep' ? SWEEP_FADE_SHARE : BLEND_FADE_SHARE;
    const span = window * share;
    events.push(...gainEvents('a', fadeOutPoints(end - span, end, SCHEDULE_CURVE_STEPS)));
    events.push(...gainEvents('b', fadeInPoints(start, start + span, SCHEDULE_CURVE_STEPS)));
    // one low end at a time, traded on a bar line near the middle across one beat with a -1.5 dB
    // constant-power midpoint dip so aligned kicks never double sub-bass headroom
    const swap = start + Math.max(1, Math.round(fitted * 0.5)) * (window / fitted);
    events.push(
      { deck: 'a', kind: 'eq', band: 'low', at: swap - beat / 2, value: 1 },
      { deck: 'a', kind: 'eq', band: 'low', at: swap, value: 0.58 },
      { deck: 'a', kind: 'eq', band: 'low', at: swap + beat / 2, value: 0 },
      { deck: 'b', kind: 'eq', band: 'low', at: start - 1e-6, value: 0 },
      { deck: 'b', kind: 'eq', band: 'low', at: swap - beat / 2, value: 0 },
      { deck: 'b', kind: 'eq', band: 'low', at: swap, value: 0.58 },
      { deck: 'b', kind: 'eq', band: 'low', at: swap + beat / 2, value: 1 },
    );
    if (style === 'filter_sweep') {
      events.push(
        { deck: 'a', kind: 'filter', filter: 'highpass', at: start, hz: 30 },
        { deck: 'a', kind: 'filter', filter: 'highpass', at: end, hz: 2000 },
        { deck: 'b', kind: 'filter', filter: 'lowpass', at: start - 1e-6, hz: 300 },
        { deck: 'b', kind: 'filter', filter: 'lowpass', at: end, hz: 20000 },
      );
    }
  }
  events.push({ deck: 'a', kind: 'stop', at: end + 1e-6 });
  const scheduled: SeamSchedule = { ...finish(events, start, window, style, degraded, style !== 'blend'), bars: fitted };
  if (stretch) scheduled.stretch = stretch;
  return done(scheduled);
}

const pick = ({ a, b }: { a: TrackTiming; b: TrackTiming }) => ({ a, b });

function finish(events: SeamEvent[], start: number, window: number, style: string, degraded: SeamDegrade[], moves: boolean, effects = false): SeamSchedule {
  events.sort((left, right) => left.at - right.at);
  const implementation = `${SEAMS_IMPLEMENTATION}+${SEAM_SCRIPT_IMPLEMENTATION}${moves ? `+${SEAM_MOVES_IMPLEMENTATION}` : ''}${effects ? `+${SEAM_EFFECTS_IMPLEMENTATION}` : ''}`;
  return {
    implementation,
    kind: 'beatmatch',
    startSeconds: start,
    windowSeconds: window,
    events,
    style,
    ...(degraded.length ? { degraded } : {}),
  };
}
