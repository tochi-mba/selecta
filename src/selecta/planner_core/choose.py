"""Choose a transition between two songs.

Exit, entry, style and length are scored together, because the evidence suggests cue and pairing
choices matter more than effect curves. Style is never random. A studio renders and audits the best
candidate, and the repair rule (`planner_core.repair`) lets each failed check steer the next
attempt. If nothing passes, a cut on the downbeat is always available, so a set can't go silent.
Rendering and auditing live in `selecta.planner.choose`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np

from selecta import flags
from selecta.analysis.key import (
    camelot_diagonal_lift,
    camelot_distance,
    camelot_energy_boost,
    camelot_moved,
    camelot_power_leap,
)
from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core import variations
from selecta.planner_core.chord_answers import (
    LINED_UP_BONUS,
    Lined,
    confirmed_words,
    lined_cues,
    moved_words,
    on_the_chords,
    told,
)
from selecta.planner_core.fit import (
    CLOSE_TEMPO,
    COLD_ENTRY_DB,
    DEFAULT_GATES,
    MIN_OVERLAP_BARS,
    STEADY_GRID,
    Gates,
    fold_ratio,
    folded_gap,
    gates_in_use,
    ishizaki_tempo_comfort,
    level_step,
    relative_level,
    timbre_window_similarity,
)
from selecta.planner_core.harmony import HARMONY_LIMIT, excess_roughness
from selecta.planner_core.move_fit import (  # noqa: F401  kept importable from here
    _MOVE_FAMILY,
    LOOP_ROOM_FIT,
    RAP_BLEND_COST,
    TEMPO_BRIDGE_FIT,
    _context_move_bonus,
    _fresh_first,
    _style_fit,
    _variety_delta,
)
from selecta.planner_core.moves import move_on, sense_on
from selecta.planner_core.playbooks import Playbook, pair_playbook
from selecta.planner_core.recipes import Recipe, Room, all_recipes
from selecta.planner_core.repair import MAX_REPAIRS  # noqa: F401  the loop's default, kept here
from selecta.planner_core.rhythm import (
    DRUM_CLASH_COST,
    ONE_DRUMMER_COST,
    clash_severity,
    rhythm_fit,
)

BLEND_MIN_CONFIDENCE = STEADY_GRID
"""Beat-locking needs a sure grid: every rated seam whose grid sat below this was disliked."""
HOOK_IN_FADE_PENALTY = 0.7
BLEND_MAX_GAP = CLOSE_TEMPO

# No family gets 4-bar overlaps: every rated one was disliked, in every genre.
_BLEND_BARS_BY_FAMILY = {
    "dance": (16, 32),
    "afro": (8, 16),
    "pop": (8, 16),
    "rnb": (8, 16),
    "hiphop": (8, 16),
    "latin": (8, 16),
    "rock": (8, 16),
    "other": (8,),
}


@dataclass(frozen=True)
class Candidate:
    recipe: Recipe
    exit_cue: Cue
    entry_cue: Cue
    bars: int
    score: float
    reasons: tuple[str, ...] = ()
    options: tuple[tuple[str, float], ...] = ()
    key_move: int = 0
    """Semitones B plays moved while it is under A (`recipes.key_move`); 0 for every move that
    plays both songs as recorded. Its recipe already makes the moved script."""


def tempo_gap(a: SongInfo, b: SongInfo) -> float:
    return abs(a.bpm / b.bpm - 1.0)


def _key_penalty(
    a: SongInfo,
    b: SongInfo,
    bars: int,
    b_camelot: str | None = None,
    *,
    exit_bar: int | None = None,
    entry_bar: int | None = None,
    playbook: Playbook | None = None,
    smart: bool = False,
) -> float:
    """Key barely matters for a cut, and matters a lot for a long overlap with tonal content.
    Under `planner.smart_routing`, scales key impact by harmonic relevance
    `rho = min(1, beats/64) * min(keyness_A, keyness_B) * trust * 0.75 * playbook.key_relevance`,
    crediting +2 clockwise energy lifts, +1 minor->major diagonals, and +7 power leaps on drops."""
    if bars <= 2:
        return 0.0
    b_key = b.camelot if b_camelot is None else b_camelot
    distance = camelot_distance(a.camelot, b_key)
    if bars <= 8 and camelot_diagonal_lift(a.camelot, b_key):
        harm = 0.12
    elif bars <= 8 and camelot_energy_boost(a.camelot, b_key):
        harm = 0.15
    elif smart and bars <= 8 and camelot_power_leap(a.camelot, b_key):
        harm = 0.25
    else:
        harm = {0: 0.0, 1: 0.0, 2: 0.4, 3: 0.75}.get(distance, 1.0)
    trust = 0.4 + 0.6 * min(a.key_confidence, b.key_confidence)
    if not smart:
        scale = 0.5 if bars <= 8 else 1.0
        return harm * scale * trust
    overlap_beats = bars * max(a.beats_per_bar, 4)
    duration_scale = min(1.0, overlap_beats / 64.0)
    if exit_bar is not None and entry_bar is not None:
        keyness = min(
            a.keyness_mean(max(exit_bar - bars, 0), exit_bar),
            b.keyness_mean(entry_bar, entry_bar + bars),
        )
        tonal_scale = 0.35 + 0.65 * keyness
    else:
        tonal_scale = 0.85
    pb_scale = playbook.key_relevance if playbook is not None else 0.75
    # Reflect ~0.75 real-world detector reliability so key labels never override clean audio
    weight = harm * duration_scale * tonal_scale * trust * (0.45 + 0.55 * pb_scale)
    return float(np.clip(weight, 0.0, 1.0))


def _vocal_clash_seconds(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int
) -> float:
    """Roughly how long both would be singing, using synced lyrics when known or bar-level
    `vocal_bars` when available."""
    bar_seconds = a.period * a.beats_per_bar
    total = 0.0
    start_a = exit_cue.time - bars * bar_seconds
    for i in range(bars * 2):
        slice_a = start_a + i * bar_seconds / 2
        slice_b = entry_cue.time + i * bar_seconds / 2
        step = bar_seconds / 2
        a_sing = a.estimated_vocal_seconds(slice_a, slice_a + step)
        b_sing = b.estimated_vocal_seconds(slice_b, slice_b + step)
        if a_sing > 0.1 and b_sing > 0.1:
            total += step
    return total


def _energy_step(a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue) -> float:
    exit_energy = float(a.energy_bars[max(exit_cue.bar - 2, 0) : exit_cue.bar].mean())
    entry_energy = float(b.energy_bars[entry_cue.bar : entry_cue.bar + 2].mean())
    return abs(exit_energy - entry_energy)


def _predicted_clash(
    a: SongInfo, b: SongInfo, exit_bar: int, entry_bar: int, bars: int, moved: int = 0
) -> float | None:
    """The overlap's excess roughness guessed from each song's stored bar chroma, before any
    render. Key labels are one number per song; this hears the actual bars that will play
    together, so a 'compatible' pair whose sections still grind is caught early. `moved`: the
    semitones a key-moved blend moves B, so its chroma is heard where it will sound."""
    if a.chroma_bars is None or b.chroma_bars is None:
        return None
    b_bars = max(int(round(bars * fold_ratio(a, b))), 1)
    chroma_a = a.chroma_bars[max(exit_bar - bars, 0) : exit_bar]
    chroma_b = b.chroma_bars[entry_bar : entry_bar + b_bars]
    if chroma_a.size == 0 or chroma_b.size == 0:
        return None
    heard_b = chroma_b.mean(axis=0)
    if moved:
        # as Harmonic matches compares them (`discovery.sweep_many`): rolled up `moved` pitches
        heard_b = np.roll(heard_b, moved)
    return excess_roughness(chroma_a.mean(axis=0), heard_b)


def _hook_in_fade(a: SongInfo, b: SongInfo, entry_cue: Cue, bars: int) -> float:
    """How much of B's fade-in is B singing, weighted by how long that fade lasts.

    A hook should land, not fade up. The one blend in the first reel that rated badly had B's
    chorus singing from its first bar through the whole overlap.
    """
    seconds = bars * b.period * b.beats_per_bar
    if seconds <= 0 or not b.vocals_known:
        return 0.0
    share = b.vocal_seconds(entry_cue.time, entry_cue.time + seconds * 0.65) / (seconds * 0.65)
    return min(share, 1.0) * min(bars / 8.0, 1.0)


def _tempo_free_landing(
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    gap: float,
    gates: Gates = DEFAULT_GATES,
    *,
    smart: bool = False,
) -> tuple[float, float] | None:
    """Rules for moves with no overlap to hide in, or None if the landing can't work.

    Returns how good the entry is and how well the vocals hand over. Under `planner.smart_routing`,
    level steps and an unintended energy drop penalize quality smoothly rather than hard-dropping
    every musical FX move (which previously emptied the pool and forced a raw `cut_on_one`).

    A tempo gap past the tempo-free gate and a cold intro refuse the move in either mode: the
    listener's first-reel lesson (a tempo-free move needs a close tempo and a real landing, not an
    intro; the delay throw across 32% into a ballad's intro was "horrible"). Smart routing once only
    scaled them down, which let a penalized move outscore a real landing. With nothing else left,
    the smart fallback (`fallback_candidate`) still plays a musical exit, a brake across a big
    slowdown, so the lesson costs no dry cut.
    """
    penalty = 1.0
    if gap > gates.tempo and folded_gap(a, b) > gates.tempo_free_gap:
        return None
    step = level_step(a, b, exit_cue.bar, entry_cue.bar)
    if step is not None and abs(step) > gates.level_step:
        if not smart:
            return None
        penalty *= max(0.45, 1.0 - (abs(step) - gates.level_step) / 8.0)
    entry_level = relative_level(b, entry_cue.bar, entry_cue.bar + 4)
    exit_level = relative_level(a, exit_cue.bar - 4, exit_cue.bar)
    if (
        entry_level is not None
        and exit_level is not None
        and entry_level < COLD_ENTRY_DB
        and exit_level >= COLD_ENTRY_DB
    ):
        return None
    if flags.on("planner.energy_intent") and entry_cue.kind != "chorus":
        # a hot exit into a much colder landing is an unintended drop, not a transition
        before = a.energy_bars[max(exit_cue.bar - 4, 0) : exit_cue.bar]
        after = b.energy_bars[entry_cue.bar : entry_cue.bar + 4]
        if before.size and after.size and float(before.mean()) - float(after.mean()) > 0.25:
            if not smart:
                return None
            penalty *= 0.65
    wait = b.vocal_free_after(entry_cue.time) if b.vocals_known and not b.instrumental else 0.0
    beat = b.period
    if smart:
        quality = {
            "chorus": 0.85,
            "drop": 0.88,
            "verse": 0.7,
            "before chorus": 0.55,
            "intro": 0.5,
            "song start": 0.45,
        }.get(entry_cue.kind, 0.45)
    else:
        quality = {"chorus": 0.85, "verse": 0.7, "before chorus": 0.5, "song start": 0.4}.get(
            entry_cue.kind, 0.45
        )
    if wait > 2 * b.period * b.beats_per_bar:
        quality *= 0.5
    before = a.vocal_free_before(exit_cue.time) if a.vocals_known and not a.instrumental else 9.0
    hand_off = before <= 2 * a.period and wait <= 2 * beat
    return quality * penalty, 1.0 if hand_off else 0.6


def _lengths_for(recipe: Recipe, a: SongInfo, b: SongInfo) -> tuple[int, ...]:
    if not recipe.beatmatched:
        return recipe.lengths
    if recipe.max_gap is not None:
        return recipe.lengths
    if flags.on("planner.smart_routing"):
        pb = pair_playbook(a, b)
        if pb.avoid_overlap:
            return ()
        preferred = (
            set(pb.blend_bars)
            | set(_BLEND_BARS_BY_FAMILY[a.family])
            | set(_BLEND_BARS_BY_FAMILY[b.family])
        )
        # Never force 4-bar blends for non-hiphop playbooks
        if pb.name != "hiphop_rnb":
            preferred.discard(4)
        return tuple(length for length in recipe.lengths if length in preferred)
    preferred = set(_BLEND_BARS_BY_FAMILY[a.family]) | set(_BLEND_BARS_BY_FAMILY[b.family])
    return tuple(length for length in recipe.lengths if length in preferred)


def _heard_length(
    chords: Lined | None, recipe: Recipe, lengths: tuple[int, ...]
) -> tuple[int, ...]:
    """The overlap the member heard on Harmonic matches (the shared bars alone), when the pair's
    usual blend lengths leave it out: a family that blends longer still gets the blend they said
    yes to, and a key-moved one is never moved over bars they did not hear (T-20261204-7673).
    Only that blend may use it, and never where a playbook keeps songs apart (no lengths)."""
    if chords is None or not chords.can_overlap or not lengths:
        return ()
    if not recipe.beatmatched or recipe.room is not None:
        return ()
    bars = chords.bars
    return (bars,) if bars in recipe.lengths and bars not in lengths else ()


SHORT_OVERLAP_BARS = 4
SHORT_OVERLAP_COST = 0.5
LEVEL_FALL_FREE_DB = 2.5
LEVEL_RISE_FREE_DB = 1.5
OUTRO_INTRO_MAX_ENERGY = 0.82
SMART_OUTRO_INTRO_MAX_ENERGY = 0.92
MODERATE_GRID = 0.62


def _safe_outro_intro_blend(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int, *, smart: bool = False
) -> bool:
    """When vocals are unknown and no vocal separator is active (e.g., hosted Cloud or Device
    without lyrics), allow beatmatched blends into B's intro from A's outro/break or late
    structural exits, while still blocking mid-song overlaps into verses/choruses."""
    max_bars = 32 if smart else 16
    if bars > max_bars:
        return False
    in_intro = (
        entry_cue.kind in ("song start", "intro") or b.section_label_at(entry_cue.bar) == "intro"
    )
    if not in_intro:
        return False
    energy_cap = SMART_OUTRO_INTRO_MAX_ENERGY if smart else OUTRO_INTRO_MAX_ENERGY
    entry_slice = b.energy_bars[entry_cue.bar : entry_cue.bar + bars]
    if entry_slice.size and float(entry_slice.mean()) > energy_cap:
        return False
    exit_label = a.section_label_at(max(exit_cue.bar - 1, 0))
    if exit_cue.kind == "outro" or exit_label in ("outro", "break"):
        exit_slice = a.energy_bars[max(exit_cue.bar - bars, 0) : exit_cue.bar]
        return not (exit_slice.size and float(exit_slice.mean()) > energy_cap)
    # In dance/afro/pop tracks, allow up to 16-bar late structural exits into B's intro when smart
    # routing is on (dance family defaults to 16/32 bars, so bars <= 8 previously blocked them all).
    late_bar_cap = 16 if smart else 8
    return (
        bars <= late_bar_cap
        and exit_cue.kind in ("after chorus", "after section", "phrase")
        and a.duration > 0
        and exit_cue.time >= a.duration * (0.60 if smart else 0.65)
    )


def _unheard_long_blend(
    recipe: Recipe, a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int,
    smart: bool, lined_up: bool,
) -> bool:
    """A long beat-matched overlap with neither lyrics nor ears to say the vocals stay apart:
    `enumerate_candidates` keeps those to outro-into-intro zones, except the shared-chords
    overlap, which the audition offered the member by ear ("both at once") before they said yes
    to it."""
    return (
        recipe.beatmatched
        and not (a.vocals_known and b.vocals_known)
        and not (smart and a.has_vocal_signal() and b.has_vocal_signal())
        and bars > 4
        and not sense_on()
        and not lined_up
        and not _safe_outro_intro_blend(a, b, exit_cue, entry_cue, bars, smart=smart)
    )


def enumerate_candidates(
    a: SongInfo,
    b: SongInfo,
    style: str | None = None,
    recipes: dict[str, Recipe] | None = None,
    exits: list[Cue] | None = None,
    entries: list[Cue] | None = None,
    gates: Gates | None = None,
    *,
    used_moves: Mapping[str, int] | None = None,
    recent_moves: Sequence[str] | None = None,
    avoid_moves: set[str] | frozenset[str] | None = None,
    preferred_moves: set[str] | frozenset[str] | None = None,
    chords: Lined | None = None,
) -> list[Candidate]:
    """Every transition worth trying between two songs, best first. A planner checking many pairs
    can pass in a few cues per song, which is far quicker than working them out each time.
    `gates` are the limits to apply (`Gates.with_overrides`), today's hand-set ones when None.
    `chords` are the bars A and B share when the member said their chords line up
    (`planner_core.chord_answers`): every option says so, and the blend on those bars is offered
    and put ahead, with B moved to meet A while they overlap where that is what lines them up
    (`cloud.key_moved_blend`, `recipes.key_move`)."""
    from selecta.planner_core.recipes.key_move import keyed

    gates = gates or gates_in_use()  # the Desktop's calibration, where it has one applied
    recipes = recipes or all_recipes()
    gap = tempo_gap(a, b)
    # beat-locking folds half and double time: an 87 and a 174 BPM song share one pulse
    blend_gap = folded_gap(a, b)
    exits = a.exit_cues()[:8] if exits is None else exits
    entries = b.entry_cues()[:10] if entries is None else entries
    # the shared-chords cues only ever pair with each other, never with the songs' own cues
    extra_exits, extra_entries = lined_cues(a, b, chords)
    extra_exits = [cue for cue in extra_exits if cue.bar not in {one.bar for one in exits}]
    extra_entries = [cue for cue in extra_entries if cue.bar not in {one.bar for one in entries}]
    added = set(extra_exits) | set(extra_entries)
    exits, entries = [*exits, *extra_exits], [*entries, *extra_entries]
    smart = flags.on("planner.smart_routing")
    min_grid = min(gates.grid, MODERATE_GRID) if smart else gates.grid
    can_beatmatch = (
        a.grid_confidence >= min_grid
        and b.grid_confidence >= min_grid
        and a.beats_per_bar == b.beats_per_bar
    )
    full_grid = a.grid_confidence >= gates.grid and b.grid_confidence >= gates.grid

    candidates: list[Candidate] = []
    own: list[float] = []  # each candidate's own score, before the deltas below (`_bridge_first`)
    avoid = avoid_moves or frozenset()
    preferred = preferred_moves or frozenset()
    used = used_moves or {}
    recent = tuple(recent_moves) if recent_moves else ()
    # how far the blend on the shared bars moves B (0: they line up as recorded), and the words
    # every option between the two says, said once here
    moves = chords.semitones if chords is not None and chords.moves_key else 0
    confirmed = confirmed_words(chords, b)
    moving = moved_words(a, b, moves) if moves else None
    for recipe in recipes.values():
        if style and recipe.name != style:
            continue
        if style is None and recipe.name in avoid:
            continue
        # Under smart routing, unlock tempo_ramp automatically in the 4.5%..8.5% tempo dead zone
        # when tempo_bridge can't carry it (e.g. vocals unknown without vocal_bars).
        ramp_unlocked = (
            smart and recipe.name == "tempo_ramp" and gates.tempo < blend_gap <= 0.085 and full_grid
        )
        if recipe.on_request and recipe.name != style and not ramp_unlocked:
            continue
        if recipe.needs_vocal_info and not a.vocals_known:
            continue
        lengths = _lengths_for(recipe, a, b)
        heard = _heard_length(chords, recipe, lengths)
        for bars in (*lengths, *heard):
            if recipe.beatmatched:
                effective = gap if recipe.max_gap is not None else blend_gap
                max_allowed_gap = recipe.max_gap or (0.055 if smart else gates.tempo)
                if not can_beatmatch or effective > max_allowed_gap:
                    continue
                # Moderate-confidence syncopated grids (0.62..0.80) cap at 8 bars so kick tightening
                # can lock cleanly without long-horizon drift.
                if smart and not full_grid and bars > 8:
                    continue
            for exit_cue in exits:
                if recipe.beatmatched and exit_cue.bar < bars + 4:
                    continue
                for entry_cue in entries:
                    lined_up = on_the_chords(
                        chords, a, b, recipe.beatmatched, recipe.room is not None, exit_cue,
                        entry_cue, bars,
                    )
                    if not lined_up and (exit_cue in added or entry_cue in added or bars in heard):
                        continue
                    unheard = _unheard_long_blend(
                        recipe, a, b, exit_cue, entry_cue, bars, smart, lined_up
                    )
                    if unheard:
                        continue
                    moved = moves if lined_up else 0
                    candidate = _score(
                        recipe, a, b, exit_cue, entry_cue, bars, gap, blend_gap, gates, moved
                    )
                    if candidate is not None:
                        own.append(candidate.score)
                        delta = 0.0
                        if recipe.name in preferred:
                            delta += 0.12
                        if style is None:
                            delta += _variety_delta(recipe.name, used, recent)
                        if lined_up:
                            delta += LINED_UP_BONUS
                        reasons = candidate.reasons
                        if chords is not None:
                            # chords is None whenever the member hasn't said yes to these two
                            reasons = told(
                                reasons,
                                lined_up,
                                exit_cue,
                                entry_cue,
                                confirmed,
                                moving if moved else None,
                            )
                        if delta != 0.0 or reasons != candidate.reasons or moved:
                            candidate = Candidate(
                                recipe=(
                                    keyed(candidate.recipe, moved) if moved else candidate.recipe
                                ),
                                exit_cue=candidate.exit_cue,
                                entry_cue=candidate.entry_cue,
                                bars=candidate.bars,
                                score=candidate.score + delta,
                                reasons=reasons,
                                options=candidate.options,
                                key_move=moved,
                            )
                        candidates.append(candidate)
    if style is None:
        candidates = _bridge_first(candidates, own)
    if style is None and any(c.recipe.name == "loop_room" for c in candidates):
        candidates = _without_needless_loops(candidates)
    return sorted(candidates, key=lambda c: -c.score)


BRIDGE_FIRST_MARGIN = 0.001


def _bridge_first(candidates: list[Candidate], own: Sequence[float]) -> list[Candidate]:
    """A pair the tempo bridge can carry gets the bridge ahead of tempo-free punctuation: sixteen
    bars of blend where the listener liked 8-bar-or-longer overlaps 16 times in 19, and called an
    echo out "probably the worst" and a delay throw "horrible" (transition-craft-2.md section 5:
    the bridge ranked first on its 6% design pair). Its fit kept it there until 9896ef60 raised
    every tempo-free move's own fit past it (T-20261201-2f11), so it is a rule now.

    Each move is held to its own score (`own`, in the order of `candidates`), before the mix's
    variety, the member's preferred moves and the shared chords, so a mix that has just bridged
    can still turn to an echo."""
    pairs = list(zip(candidates, own, strict=True))
    bridges = [score for candidate, score in pairs if candidate.recipe.name == "tempo_bridge"]
    if not bridges:
        return candidates
    ceiling = max(bridges) - BRIDGE_FIRST_MARGIN
    held = []
    for candidate, score in pairs:
        if candidate.recipe.beatmatched or score <= ceiling:
            held.append(candidate)
        else:
            held.append(replace(candidate, score=round(candidate.score - (score - ceiling), 4)))
    return held


def _without_needless_loops(candidates: list[Candidate]) -> list[Candidate]:
    """A loop is for a pair with nowhere natural to blend. Where any 8-bar-or-longer blend over
    the songs' own bars exists, the loops go, so one never outranks the real thing."""
    natural = any(
        c.recipe.beatmatched and c.recipe.room is None and c.bars >= MIN_OVERLAP_BARS
        for c in candidates
    )
    if not natural:
        return candidates
    return [c for c in candidates if c.recipe.name != "loop_room"]


def exits_after(a: SongInfo, leave_after: float | None) -> list[Cue] | None:
    """Every place A could finish once it has played for long enough, or None for no limit. The
    Desktop seam request's `leave_after`, here so Cloud planning narrows A's exits the same way."""
    if leave_after is None:
        return None
    found = [cue for cue in a.exit_cues() if a.bar_time(cue.bar) >= leave_after]
    return found or a._exit_cues_after(leave_after, True)


def styles_for_language(language: str, stems: str = "sometimes") -> set[str] | None:
    """Translate human-facing intent into a recipe family, not one compulsory effect.

    `wordplay` allows every recipe for now: word cuts come from the link search, which the set
    planner doesn't draw on yet. Stem recipes will return here, gated by `stems`, once they're real.
    """
    families = {
        "seamless": {"bass_swap_blend", "filter_sweep", "tempo_ramp", "loop_room", "tempo_bridge"},
        "punchy": {
            "cut_on_one",
            "echo_out",
            "delay_throw",
            "drop_swap",
            "hp_tension_cut",
            "vinyl_brake",
            "loop_roll_build",
        },
    }
    family = families.get(language)
    if family is None:
        return None
    # moves turned off in this build drop out; a family with none left means any move that's on
    return {move for move in family if move_on(move)} or None


# planner.phrase_offsets: how well two songs' phrase grids agree where B comes in, by the level they
# still agree at. Listeners count 8-bar phrases inside 16- and 32-bar sections, so an offset breaks
# every level above it ("Smooth DJ mix transitions", after Lerdahl and Jackendoff; real DJ blends
# peak at 32-beat multiples, Kim et al. 2020).
PHRASE_LEVELS = ((32, 1.0), (16, 0.8), (8, 0.5), (4, 0.2))
PHRASE_OFFSET_WEIGHT = 0.2


def phrase_offset_fit(a: SongInfo, b: SongInfo, a_bar: int, b_bar: int) -> float | None:
    """1.0 when A at `a_bar` and B at `b_bar` sit at the same place in their 32-bar phrase grids
    (counted from each one's section start), down to 0 when they are not even 4 bars apart."""
    a_section, b_section = a.section_at(a_bar), b.section_at(b_bar)
    if a_section is None or b_section is None:
        return None
    offset = abs((a_bar - int(a_section["start_bar"])) - (b_bar - int(b_section["start_bar"])))
    return next((fit for level, fit in PHRASE_LEVELS if offset % level == 0), 0.0)


def _peak_into_intro(a: SongInfo, b: SongInfo, a_leaves: int, b_at: int) -> bool:
    """A leaves from its chorus or its drop while B is still in its intro: the momentum drops
    ("don't mix from a high-intensity section into an intro", Mixed In Key)."""
    section = a.section_at(max(a_leaves - 1, 0))
    if section is None or b.section_label_at(b_at) != "intro":
        return False
    return section["label"] == "chorus" or (
        flags.on("analysis.drops") and int(section["start_bar"]) in a.drop_start_bars()
    )


def _score(
    recipe: Recipe,
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    bars: int,
    gap: float,
    blend_gap: float | None = None,
    gates: Gates = DEFAULT_GATES,
    moved: int = 0,
) -> Candidate | None:
    """`moved`: the semitones a key-moved blend moves B while it plays under A, so its key is
    weighed as it will sound, never as recorded."""
    smart = flags.on("planner.smart_routing")
    b_key = camelot_moved(b.camelot, moved) if moved else b.camelot
    if camelot_distance(a.camelot, b_key) >= gates.keys:
        # Under smart routing, key distance never kills 0-2 bar tempo-free FX exits (echo_out,
        # reverb_wash, drop_swap, hp_tension_cut, vinyl_brake) where harmonic overlap is near zero.
        if not smart or (recipe.beatmatched and bars > 2):
            return None
    blend_gap = gap if blend_gap is None else blend_gap
    room = None
    if recipe.room is not None:
        # a move that builds its own overlap says where it is, or that it doesn't belong here
        room = recipe.room(a, b, exit_cue, entry_cue, bars)
        if room is None:
            return None
    together = bars if room is None else room.overlap_bars
    reasons = [f"{exit_cue.kind} into {entry_cue.kind}"]
    vocal_term = 1.0
    entry_quality = entry_cue.quality
    exit_quality = exit_cue.quality
    if recipe.beatmatched and flags.on("analysis.phrases"):
        # B's first downbeat lands where A starts a phrase, so the join reads as intended
        b_enters = exit_cue.bar - bars if room is None else room.b_enters_bar
        if a.phrase_starts().get(b_enters, 0.0) >= 0.6:
            exit_quality = min(1.0, exit_quality + 0.1)
            reasons.append("B enters on A's phrase line")
    vocal_checked = (a.vocals_known and b.vocals_known) or (
        smart and a.has_vocal_signal() and b.has_vocal_signal()
    )
    if recipe.beatmatched and vocal_checked:
        # a made room is clean bars of A by design, so only B can sing in it
        clash = 0.0 if room else _vocal_clash_seconds(a, b, exit_cue, entry_cue, bars)
        limit = 1.5 if (a.family == "hiphop" or b.family == "hiphop") else 2.5
        if clash > limit:
            return None
        vocal_term = 1.0 - clash / limit * 0.6
        if clash == 0:
            reasons.append("vocals take turns")
        share = _hook_in_fade(a, b, entry_cue, together)
        vocal_term *= 1.0 - HOOK_IN_FADE_PENALTY * share
    placed = _placement(
        recipe, a, b, exit_cue, entry_cue, bars, room, together, smart, entry_quality, reasons
    )
    if placed is None:
        return None
    entry_quality, phrase_term = placed
    motivation = 1.0
    if not recipe.beatmatched:
        free = _tempo_free_terms(recipe, a, b, exit_cue, entry_cue, gap, gates, smart, reasons)
        if free is None:
            return None
        entry_quality, vocal_term, motivation = free
    pb = pair_playbook(a, b) if smart else None
    key_penalty = _key_penalty(
        a, b, together, b_key, exit_bar=exit_cue.bar, entry_bar=entry_cue.bar, playbook=pb,
        smart=smart,
    )
    if key_penalty >= 0.75:
        return None
    if recipe.beatmatched and bars >= 4 and flags.on("planner.true_key"):
        # hear the overlap's harmony from the stored chroma, not just the key labels
        heard = bars if room is None else room.loop_bars
        excess = _predicted_clash(a, b, exit_cue.bar, entry_cue.bar, heard, moved)
        if excess is not None:
            key_penalty = max(key_penalty, min(max(excess, 0.0) / HARMONY_LIMIT, 1.0))
            clash_drop = HARMONY_LIMIT * 1.15 if smart else HARMONY_LIMIT * 0.75
            if excess >= clash_drop:
                return None
    energy_step = _energy_step(a, b, exit_cue, entry_cue)
    energy_term = max(0.0, 1.0 - energy_step / 0.35)
    fit = _style_fit(recipe, a, b, bars, blend_gap if recipe.beatmatched else gap)
    rhythm_severity = 0.0
    if recipe.beatmatched and room is None and flags.on("planner.rhythm_fit"):
        rhythm_severity = clash_severity(rhythm_fit(a, b, exit_cue.bar, entry_cue.bar, bars))
    if smart:
        # Gated 9-term psychoacoustic composite (Smooth Mixes Lock Beat, Phrase and Bass)
        base = _smart_base(
            recipe, a, b, exit_cue, entry_cue, together, gap, exit_quality, entry_quality,
            vocal_term, rhythm_severity, key_penalty, energy_term
        )
        pb_bonus = 0.06 if (pb is not None and recipe.name in pb.preferred_moves) else 0.0
        # Context-driven move boost: reward signature moves for the exact musical moment
        context_bonus = _context_move_bonus(
            recipe, a, b, exit_cue, entry_cue, together, gap, blend_gap, pb
        )
        # the move's best variation for this pair (`vary.<move>`): how well it fits moves the
        # move up or down a little, and its plain words join the reasons
        variation_bonus, variation_words = variations.scoring_bonus(
            recipe.name, a, b, exit_cue, entry_cue, bars
        )
        if variation_words:
            reasons.append(variation_words)
        score = (
            (0.72 * base + 0.28 * fit + pb_bonus + context_bonus + variation_bonus)
            * motivation
            * phrase_term
        )
    else:
        level_scale = 0.7 + 0.3 * _level_term(a, b, exit_cue, entry_cue, together)
        score = (
            (
                0.25 * exit_quality
                + 0.20 * entry_quality
                + 0.20 * fit
                + 0.15 * energy_term
                + 0.10 * (1.0 - key_penalty)
                + 0.10 * vocal_term
            )
            * level_scale
            * motivation
            * phrase_term
        )
    # with the hand-set gate, 4 bars or fewer; a calibrated one counts from its own length
    hand_set = gates.overlap == MIN_OVERLAP_BARS
    short = bars <= SHORT_OVERLAP_BARS if hand_set else bars < gates.overlap
    if recipe.beatmatched and short:
        # all six rated overlaps this short were disliked, against 13 of 16 liked at 8 bars or more
        score *= SHORT_OVERLAP_COST
    if recipe.beatmatched and room is None and flags.on("planner.rhythm_fit"):
        # two drum patterns that fight: a bass-swap blend or filter sweep lets one song's drums
        # sound at a time (`recipes.blend`), which hides most of it; any other overlap can't
        if rhythm_severity > 0.0:
            hidden = (
                recipe.name in {"bass_swap_blend", "filter_sweep"}
                if smart
                else recipe.name == "bass_swap_blend"
            )
            score *= 1.0 - (ONE_DRUMMER_COST if hidden else DRUM_CLASH_COST) * rhythm_severity
            reasons.append("one song's drums at a time" if hidden else "the drum patterns fight")
    return Candidate(recipe, exit_cue, entry_cue, bars, round(score, 4), tuple(reasons))


def _placement(
    recipe: Recipe, a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int,
    room: Room | None, together: int, smart: bool, entry_quality: float, reasons: list[str],
) -> tuple[float, float] | None:
    """Where B lands against A's phrases (a step of `_score`): B's entry quality, lifted when
    its chorus or drop lands as A leaves, and the phrase term; None when A's peak runs into B's
    intro without smart routing. Adds its reasons to `reasons`."""
    phrase_term = 1.0
    placing = flags.on("planner.phrase_offsets")
    if recipe.beatmatched:
        # B walks `fold` of its own bars for each of A's, so the landing bar scales with it
        landing = entry_cue.bar + round(together * fold_ratio(a, b))
        if landing in b.chorus_start_bars():
            entry_quality = min(1.0, entry_quality + 0.25)
            reasons.append("B's chorus lands as A leaves")
        elif flags.on("planner.breakdown_swap") and landing in b.drop_start_bars():
            # the breakdown swap: B's run-in plays under A, and B's drop is the one that lands
            entry_quality = min(1.0, entry_quality + 0.25)
            reasons.append("B's drop lands as A leaves")
        if placing:
            if _peak_into_intro(a, b, exit_cue.bar, landing):
                if not smart:
                    return None
                # Short tracks ending on a chorus or songs with long intros (e.g. 24-32 bars)
                # should rank below chorus-landing blends rather than emptying the blend pool.
                phrase_term *= 0.65
            b_enters = exit_cue.bar - bars if room is None else room.b_enters_bar
            same_pulse = fold_ratio(a, b) == 1
            fit = phrase_offset_fit(a, b, b_enters, entry_cue.bar) if same_pulse else None
            if fit is not None:
                phrase_term = 1.0 - PHRASE_OFFSET_WEIGHT * (1.0 - fit)
                if fit == 1.0:
                    reasons.append("the two songs' phrases line up")
    elif (
        placing
        and recipe.name != "cut_on_one"
        and _peak_into_intro(a, b, exit_cue.bar, entry_cue.bar)
    ):
        if not smart:
            return None
        # Penalize peak-into-intro FX exits smoothly rather than deleting every FX move and
        # leaving cut_on_one as the sole survivor.
        phrase_term *= 0.72
    return entry_quality, phrase_term


def _tempo_free_terms(
    recipe: Recipe, a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, gap: float,
    gates: Gates, smart: bool, reasons: list[str],
) -> tuple[float, float, float] | None:
    """A move without beat-matching (a step of `_score`): B's entry quality, the vocal term
    and how motivated the move is here; None when B has nowhere clean to land. Adds its reasons
    to `reasons`."""
    motivation = 1.0
    landing = _tempo_free_landing(a, b, exit_cue, entry_cue, gap, gates, smart=smart)
    if landing is None:
        return None
    entry_quality, vocal_term = landing
    if vocal_term > 0.9:
        reasons.append("one voice hands straight to the next")
    if flags.on("planner.motivated_punctuation") and recipe.name != "delay_throw":
        # punctuation needs an audible reason: a thought just finished, or the song's own
        # structure turned. Without one, a cut or echo reads as a mistake, not a moment.
        # (delay_throw already demands a line ending at the exit.)
        structural = exit_cue.kind in {"after chorus", "after section", "outro"}
        line_done = (
            a.vocals_known
            and not a.instrumental
            and a.vocal_free_before(exit_cue.time) <= 2.0 * a.period
        )
        if structural or line_done:
            reasons.append("a moment worth marking")
        else:
            motivation = 0.35
    # Move-specific failure-mode guards (DJ craft):
    # 1. Never hype a drop_swap or loop_roll_build into a quiet cold intro
    if recipe.name in {"drop_swap", "loop_roll_build"}:
        entry_is_hype = entry_cue.kind in {"chorus", "drop", "hook"} or b.energy >= a.energy
        if not entry_is_hype:
            motivation *= 0.65
    # 2. Don't turntable-brake over active singing (sounds goofy on vocals; shines on beats)
    if recipe.name == "vinyl_brake" and a.vocals_known and not a.instrumental:
        brake_vocals = a.vocal_seconds(max(0.0, exit_cue.time - a.period * 2.0), exit_cue.time)
        if brake_vocals > 0.35:
            motivation *= 0.55
    return entry_quality, vocal_term, motivation


def _smart_base(
    recipe: Recipe, a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, together: int,
    gap: float, exit_quality: float, entry_quality: float, vocal_term: float,
    rhythm_severity: float, key_penalty: float, energy_term: float,
) -> float:
    """The gated 9-term psychoacoustic composite of smart routing (a step of `_score`)."""
    s_struct = 0.55 * exit_quality + 0.45 * entry_quality
    s_timbre = timbre_window_similarity(a, b, exit_cue.bar, entry_cue.bar, together)
    s_tempo = (
        ishizaki_tempo_comfort(a, b)
        if recipe.beatmatched
        else max(0.35, 1.0 - min(gap, 0.25) * 2.0)
    )
    s_rhythm = max(0.0, 1.0 - rhythm_severity)
    s_harm = 1.0 - key_penalty
    s_loud = _level_term(a, b, exit_cue, entry_cue, together)
    a_cent = a.centroid_mean(max(exit_cue.bar - 4, 0), exit_cue.bar)
    b_cent = b.centroid_mean(entry_cue.bar, entry_cue.bar + 4)
    s_spec = max(0.0, 1.0 - abs(a_cent - b_cent) / 3000.0)
    return (
        0.22 * s_struct
        + 0.20 * s_timbre
        + 0.12 * vocal_term
        + 0.12 * s_tempo
        + 0.10 * s_rhythm
        + 0.10 * s_harm
        + 0.07 * energy_term
        + 0.04 * s_loud
        + 0.03 * s_spec
    )


def _level_term(a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int) -> float:
    """How level the set stays across this seam, 0 to 1. Most warnings on rendered seams were the
    level falling away after them, and that can be seen coming from the numbers already to hand."""
    step = level_step(a, b, exit_cue.bar, entry_cue.bar + bars)
    if step is None:
        return 1.0
    return max(0.0, 1.0 - max(-step - LEVEL_FALL_FREE_DB, step - LEVEL_RISE_FREE_DB, 0.0) / 6.0)


def _key(candidate: Candidate) -> tuple:
    return (
        candidate.recipe.name,
        candidate.exit_cue.bar,
        candidate.entry_cue.bar,
        candidate.bars,
    )


def fallback_candidate(
    a: SongInfo,
    b: SongInfo,
    *,
    exclude: set[str] | frozenset[str] = frozenset(),
    exits: list[Cue] | None = None,
    used_moves: Mapping[str, int] | None = None,
    recent_moves: Sequence[str] | None = None,
) -> Candidate:
    """Context-aware musical fallback when no higher-ranked blend clears audit. Under
    `planner.smart_routing`, chooses the best-fitting untried tempo-free musical move
    (`hp_tension_cut`, `drop_swap`, `reverb_wash`, `vinyl_brake`, `echo_out`) before resorting to
    a dry `cut_on_one`. With `planner.smart_routing` off, returns `cut_on_one` directly.

    `exits` are the places A may finish (`exits_after`, the planner loop's own), so the fallback
    never leaves A before the transition into it ends (C1). With `planner.mix_variety` the mix's
    earlier moves (`used_moves`, `recent_moves`) are heard too (C3): a fallback move that would
    repeat the one just played, or break the technique ledger, is tried after the others."""
    recipes = all_recipes()
    exits = (
        exits
        or a.exit_cues()
        or [
            Cue(
                a.bar_at(a.duration * 0.7),
                a.bar_time(a.bar_at(a.duration * 0.7)),
                "fallback",
                0.2,
                0,
            )
        ]
    )
    entries = b.entry_cues() or [Cue(0, b.bar_time(0), "song start", 0.5, 0)]
    exit_cue, entry_cue = exits[0], entries[0]
    if flags.on("planner.smart_routing"):
        gap = tempo_gap(a, b)
        energy_lift = b.energy - a.energy
        preferred_order: list[str]
        if entry_cue.kind in {"drop", "chorus"} or energy_lift >= 0.12:
            preferred_order = [
                "hp_tension_cut",
                "drop_swap",
                "echo_out",
                "reverb_wash",
                "cut_on_one",
            ]
        elif b.bpm < a.bpm * 0.90 and gap > 0.08:
            preferred_order = ["vinyl_brake", "echo_out", "reverb_wash", "cut_on_one"]
        elif energy_lift <= -0.12:
            preferred_order = ["reverb_wash", "echo_out", "hp_tension_cut", "cut_on_one"]
        else:
            preferred_order = ["echo_out", "hp_tension_cut", "reverb_wash", "cut_on_one"]
        if flags.on("planner.mix_variety") and (used_moves or recent_moves):
            preferred_order = _fresh_first(preferred_order, recent_moves or ())
        for name in preferred_order:
            if name != "cut_on_one" and name in exclude:
                continue
            recipe = recipes.get(name)
            if recipe is None:
                continue
            bars = recipe.lengths[0] if recipe.lengths else 0
            if recipe.make(a, b, exit_cue, entry_cue, bars) is not None:
                return Candidate(
                    recipe,
                    exit_cue,
                    entry_cue,
                    bars,
                    0.0,
                    ("smooth fallback when blends didn't clear audit",),
                )
    return Candidate(
        recipes["cut_on_one"], exit_cue, entry_cue, 0, 0.0, ("nothing else cleared the bar",)
    )
