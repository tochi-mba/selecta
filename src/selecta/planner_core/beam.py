"""Choose an order of songs, looking a few steps ahead.

Every pair gets a cheap score first, from numbers already known. Only the few best are checked for a
real transition, which keeps planning fast enough to run while someone waits.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from selecta import flags
from selecta.analysis.key import (
    camelot_diagonal_lift,
    camelot_distance,
    camelot_energy_boost,
    camelot_power_leap,
)
from selecta.analysis.song import SongInfo
from selecta.planner_core import stop
from selecta.planner_core.arc import target_energy
from selecta.planner_core.choose import enumerate_candidates, styles_for_language
from selecta.planner_core.chord_answers import CHORDS_PULL, CONFIRMED, Lined
from selecta.planner_core.fit import CLOSE_TEMPO, FAR_KEYS, STEADY_GRID, TimbreSpace, folded_gap
from selecta.planner_core.memory import SeamMemory
from selecta.planner_core.names import clean_artist
from selecta.planner_core.wordreel import (
    BLEND_MAX_GAP,
    BLEND_MAX_KEY_DISTANCE,
    BLEND_MIN_GRID,
    ride_entry_line,
    ride_exit_line,
)

ARTIST_SEPARATION = 10
"""No artist comes back within this many songs."""
CHECK_PER_STEP = 4
LOOK_PER_STEP = 40
FRESHNESS = 0.03
PLAN_EXITS = 2
PLAN_ENTRIES = 3
LINK_BONUS = 0.25
WORDPLAY_LINK_BONUS = 0.5


BELONGING = 0.3
MEMORY_WEIGHT = 0.5
ORDER_PASSES = 2
ORDER_REACH = 6
ORDER_MUST_GAIN = 0.01
SHAKY_GRID = STEADY_GRID
TOO_FAR_APART = 0.3
"""Past this, even at half or double time, nothing can carry two songs but an effect or a cut."""
MOVE_NAMES = {
    "vocal_ride": "vocal ride",
    "stem_arrange": "strip and land",
    "stem_studio": "shape",
    "bass_swap_blend": "blend",
    "filter_sweep": "filter sweep",
    "tempo_ramp": "tempo ramp",
    "loop_room": "loop and blend",
    "tempo_bridge": "tempo bridge",
    "word_blend": "word blend",
    "word_exchange": "call and response",
    "phrase_roll": "phrase roll",
    "word_cut": "word cut",
    "cut_on_one": "cut",
    "echo_out": "echo out",
    "delay_throw": "delay throw",
    "reverb_wash": "reverb wash",
    "drop_swap": "drop swap",
    "hp_tension_cut": "filter drop",
    "vinyl_brake": "vinyl brake",
    "loop_roll_build": "loop roll",
    "mashup": "mashup",
    "acapella_out": "vocals out",
    "backspin": "backspin",
    "reverse_reverb": "reverse swell",
}
HANDOFF_WEIGHT = 0.45
MIX_FIT_WEIGHT = 0.25
SAME_ARTIST_COST = 0.3
SURE_GRID = 0.9
OFF_MENU_PENALTY = 0.3
# planner.style_trajectory: how far keeping to the set's heading pulls, below energy and tempo fit
TRAJECTORY_WEIGHT = 0.15
# planner.moments: a key lift into more energy is a moment; one is wanted every MOMENT_MINUTES or
# so, at a peak of the energy shape, and not before ("save key energy boosts for every 20-30
# minutes", Mixed In Key). A moment out of turn gives back the quick score's own small lift bonus.
MOMENT_MINUTES = 20.0
MOMENT_BONUS = 0.12
MOMENT_OUT_OF_TURN = -0.06
MOMENT_PEAK = 0.75
# how long a song plays in a mix, for counting minutes along a path (a club mix plays 3-4 minutes)
PLAYED_SECONDS = 210.0


@dataclass(frozen=True)
class PlannedSong:
    song: SongInfo
    transition: str | None
    reason: str


UNKNOWN_ARTISTS = frozenset({"", "unknown artist", "unknown", "various artists"})
"""Names that say nobody knows who made the song, not that one act made all of them."""


def _artist(song: SongInfo) -> str:
    """Who to keep apart in a mix. A song whose artist isn't known stands alone: on staging
    2026-11-29 a library of 36 uploads, every one \"Unknown artist\", could never follow one
    song with another, so every mix came back one song long."""
    name = clean_artist(song.artist).casefold().strip()
    return f"\0{song.id}" if name in UNKNOWN_ARTISTS else name


def _quick_score(
    a: SongInfo,
    b: SongInfo,
    progress: float,
    energy_range: tuple[float, float],
    space: TimbreSpace | None,
    linked: set[tuple[int, int]],
    arc: str = "slow_burn",
    energy_arc: Sequence[float] | None = None,
    link_bonus: float = LINK_BONUS,
    keys_count: bool = True,
) -> float:
    """How promising a pair looks, from numbers already to hand. With `keys_count` False (the
    member said these two's chords don't line up) their keys earn them nothing, as if unrelated."""
    low, high = energy_range
    level = (b.energy - low) / max(high - low, 1e-6)
    fit = 1.0 - abs(level - target_energy(progress, arc, energy_arc))
    tempo = max(0.0, 1.0 - folded_gap(a, b) / 0.2)
    key = 1.0 - min(camelot_distance(a.camelot, b.camelot), 4) / 4.0 if keys_count else 0.0
    lift = 0.0
    if keys_count and progress < 0.85 and b.energy > a.energy:
        if camelot_diagonal_lift(a.camelot, b.camelot) or camelot_energy_boost(
            a.camelot, b.camelot
        ):
            lift = 0.06
        elif progress >= 0.45 and camelot_power_leap(a.camelot, b.camelot):
            lift = 0.05
    distance = space.distance(a, b) if space is not None else None
    timbre = 1.0 - min(distance, 2.0) / 2.0 if distance is not None else 0.5
    score = 0.25 * fit + 0.3 * tempo + 0.2 * key + 0.25 * timbre + lift
    return score + (link_bonus if (a.id, b.id) in linked else 0.0)


class _Riders:
    """Which songs have a line to ride out on or bring a voice in on, worked out once."""

    def __init__(self) -> None:
        self._out: dict[int, bool] = {}
        self._in: dict[int, bool] = {}

    def can_leave(self, song: SongInfo) -> bool:
        if song.id not in self._out:
            self._out[song.id] = ride_exit_line(song) is not None
        return self._out[song.id]

    def can_enter(self, song: SongInfo) -> bool:
        if song.id not in self._in:
            self._in[song.id] = ride_entry_line(song) is not None
        return self._in[song.id]


def can_ride(a: SongInfo, b: SongInfo, riders: _Riders) -> bool:
    return (
        a.beats_per_bar == b.beats_per_bar
        and min(a.grid_confidence, b.grid_confidence) >= BLEND_MIN_GRID
        and abs(a.bpm / b.bpm - 1.0) <= BLEND_MAX_GAP
        and camelot_distance(a.camelot, b.camelot) <= BLEND_MAX_KEY_DISTANCE
        and riders.can_leave(a)
        and riders.can_enter(b)
    )


def ratings_lean(a: SongInfo, b: SongInfo, overlapping: bool = True) -> float:
    """How these two look against what the rated seams had in common, up to 1. Overlaps within
    4.5% of each other's felt tempo were liked 16 times in 19, and once in 10 beyond that. Songs
    five or more keys apart were liked 2 in 11, and a beat grid under 0.8 was liked 4 in 15."""
    lean = 1.0
    if overlapping and folded_gap(a, b) > CLOSE_TEMPO:
        lean *= 0.3
    if camelot_distance(a.camelot, b.camelot) >= FAR_KEYS:
        lean *= 0.35
    if min(a.grid_confidence, b.grid_confidence) < SHAKY_GRID:
        lean *= 0.45
    return lean


def handoff_quality(a: SongInfo, b: SongInfo, riders: _Riders) -> float:
    """How good the best move between two songs should sound, going by what the listener rated."""
    if folded_gap(a, b) > TOO_FAR_APART:
        return -1.0
    if (
        a.beats_per_bar != b.beats_per_bar
        or min(a.grid_confidence, b.grid_confidence) < BLEND_MIN_GRID
    ):
        return 0.1
    gap = folded_gap(a, b)
    if can_ride(a, b, riders):
        return ratings_lean(a, b)
    if gap <= BLEND_MAX_GAP:
        return 0.75 * ratings_lean(a, b)
    return 0.2 * ratings_lean(a, b, overlapping=False) if gap <= 0.3 else 0.1


def what_is_known(a: SongInfo, b: SongInfo, memory: SeamMemory) -> float:
    """What past renders and ratings say about this hand-over, and about others like it."""
    return memory.pair_value(a.id, b.id) + memory.learned_fit(a, b) - 1.0


def _reason(a: SongInfo, b: SongInfo, move, end_id, links, memory: SeamMemory) -> str:
    """Why B follows A in a planned mix, in a few words."""
    if b.id == end_id:
        return "your requested destination"
    if (a.id, b.id) in links:
        return "shares a phrase"
    if memory.chords_pull(a.id, b.id):
        return CONFIRMED
    return move.recipe.name.replace("_", " ")


class _Cues:
    """Each song's best few cues, worked out once."""

    def __init__(self) -> None:
        self._exits: dict[int, list] = {}
        self._entries: dict[int, list] = {}

    def exits(self, song: SongInfo) -> list:
        if song.id not in self._exits:
            self._exits[song.id] = song.exit_cues()[:PLAN_EXITS]
        return self._exits[song.id]

    def entries(self, song: SongInfo) -> list:
        if song.id not in self._entries:
            self._entries[song.id] = song.entry_cues()[:PLAN_ENTRIES]
        return self._entries[song.id]


SIGNATURE_FX_MOVES = frozenset(
    {"vinyl_brake", "loop_roll_build", "drop_swap", "hp_tension_cut", "echo_out", "reverb_wash"}
)
"""High-signature punctuation moves that real DJs avoid repeating back-to-back."""


def _best_move(
    a: SongInfo,
    b: SongInfo,
    allowed: set[str] | None,
    cues: _Cues,
    *,
    prev_move: str | None = None,
    move_streak: int = 0,
    chords: Lined | None = None,
):
    candidates = enumerate_candidates(
        a, b, exits=cues.exits(a), entries=cues.entries(b), chords=chords
    )
    if allowed is not None:
        candidates = [candidate for candidate in candidates if candidate.recipe.name in allowed]
    if not candidates:
        return None
    if prev_move is None:
        return candidates[0]

    def varied_score(cand) -> float:
        name = cand.recipe.name
        score = cand.score
        if name == prev_move:
            if name in SIGNATURE_FX_MOVES:
                score *= 0.55
            elif move_streak >= 3:
                score *= 0.94
        return score

    return max(candidates, key=varied_score)


def _is_moment(a: SongInfo, b: SongInfo) -> bool:
    return b.energy > a.energy and camelot_energy_boost(a.camelot, b.camelot)


def _moment_delta(
    path: list[PlannedSong],
    current: SongInfo,
    song: SongInfo,
    progress: float,
    arc: str,
    energy_arc: Sequence[float] | None,
) -> float:
    """A moment's pull: due (MOMENT_MINUTES since the last) at a peak of the energy shape, it is
    wanted; any other time it gives back the small lift bonus the quick score gave it."""
    if not _is_moment(current, song):
        return 0.0
    played = 0.0
    for earlier, later in zip(reversed(path[:-1]), reversed(path), strict=False):
        played += min(later.song.duration, PLAYED_SECONDS)
        if _is_moment(earlier.song, later.song):
            break
    else:
        played = MOMENT_MINUTES * 60.0  # none yet: the first is due
    due = played >= MOMENT_MINUTES * 60.0
    peak = target_energy(progress, arc, energy_arc) >= MOMENT_PEAK
    return MOMENT_BONUS if due and peak else MOMENT_OUT_OF_TURN


def plan_set(
    songs: list[SongInfo],
    start_id: int | None = None,
    count: int = 20,
    width: int = 3,
    mix_language: str = "balanced",
    stems: str = "sometimes",
    links: set[tuple[int, int]] | None = None,
    arc: str = "slow_burn",
    seed: int | None = None,
    steady: float = 0.35,
    belongs: dict[int, float] | None = None,
    link_bonus: float = LINK_BONUS,
    memory: SeamMemory | None = None,
    end_id: int | None = None,
    energy_arc: Sequence[float] | None = None,
) -> list[PlannedSong]:
    """A set of up to `count` songs from `songs`, starting at `start_id`, following the energy
    shape `arc`. `links` holds pairs that share a phrase, which get a head start. With a `seed`,
    close calls can go either way, so two builds of the same mix don't come out the same. `steady`
    is how strongly to prefer pairs that can carry a real move, and `belongs` says which songs
    suit this mix most, from 0 to 1. `link_bonus` is how far a shared phrase pulls: a little in most
    mixes, where most links can't be used, and a long way in a mix that's about them. `memory` is
    what past renders found, so hand-overs already known to work are worth more, and the member's
    answers on Harmonic matches (`planner_core.chord_answers`): a yes pulls two of `songs`
    together and offers the blend on their shared chords, a no takes their keys' credit away."""
    rng = None if seed is None else np.random.default_rng(seed)
    if not songs:
        if end_id is not None:
            raise ValueError("Cannot reach the requested destination with an empty library")
        return []
    links = links or set()
    first = next((song for song in songs if song.id == start_id), songs[0])
    destination = next((song for song in songs if song.id == end_id), None)
    if end_id is not None and destination is None:
        raise ValueError(f"destination song {end_id} is not in the planning library")
    if destination is not None and count == 1:
        if start_id is not None and start_id != destination.id:
            raise ValueError("a one-song mix cannot start and finish on different songs")
        first = destination
    elif destination is not None and first.id == destination.id:
        if start_id is not None:
            raise ValueError("the start song and destination are the same")
        opening_options = [song for song in songs if song.id != destination.id]
        if not opening_options:
            raise ValueError("a destination mix needs at least two songs")
        first = opening_options[0]
    allowed = styles_for_language(mix_language, stems)
    space = TimbreSpace.fit(songs)
    energies = np.array([song.energy for song in songs])
    energy_range = (float(energies.min()), float(energies.max()))
    cues = _Cues()
    riders = _Riders()
    belongs = belongs or {}
    memory = memory or SeamMemory()
    # a mix from a few artists can't keep them ten songs apart, and shouldn't stop short for it
    # (and a library by one artist keeps none apart: it is still a mix)
    separation = min(ARTIST_SEPARATION, len({_artist(song) for song in songs}) // 2)

    def pair_score(a: SongInfo, song: SongInfo, progress: float) -> float:
        """How good it is for this song to follow that one, at this point in the mix."""
        return (
            _quick_score(
                a,
                song,
                progress,
                energy_range,
                space,
                links,
                arc,
                energy_arc,
                link_bonus,
                memory.keys_count(a.id, song.id),
            )
            + steady * handoff_quality(a, song, riders)
            + BELONGING * belongs.get(song.id, 0.0)
            + MEMORY_WEIGHT * what_is_known(a, song, memory)
            + CHORDS_PULL * memory.chords_pull(a.id, song.id)
            + memory.song_lift(song.id)
        )

    heading = flags.on("planner.style_trajectory")
    timed = flags.on("planner.moments")
    beams: list[tuple[float, list[PlannedSong]]] = [
        (0.0, [PlannedSong(first, None, "You started here")])
    ]
    for step in range(1, min(count, len(songs))):
        # a plan nobody waits for any more ends here, between songs (planner_core.stop)
        stop.check()
        progress = step / max(count - 1, 1)
        expanded: list[tuple[float, list[PlannedSong]]] = []
        for total, path in beams:
            current = path[-1].song
            used = {item.song.id for item in path}
            recent = {_artist(item.song) for item in path[-separation:]} if separation else set()
            is_destination_step = end_id is not None and step == min(count, len(songs)) - 1
            options = [
                (
                    pair_score(current, song, progress),
                    song,
                )
                for song in songs
                if song.id not in used
                and _artist(song) not in recent
                and (end_id is None or song.id != end_id or is_destination_step)
                and (not is_destination_step or song.id == end_id)
            ]
            if is_destination_step and destination is not None and destination.id not in used:
                # A requested destination is allowed to override the usual artist-spacing rule.
                # The listener explicitly asked to reach this song; the route still scores its
                # handoff and searches alternative bridges earlier in the beam.
                options = [(score, song) for score, song in options if song.id != destination.id]
                options.append((pair_score(current, destination, progress), destination))
            if heading and space is not None:
                before = path[-2].song if len(path) >= 2 else None
                options = [
                    (
                        score
                        + TRAJECTORY_WEIGHT * (space.trajectory_fit(before, current, song) or 0.0),
                        song,
                    )
                    for score, song in options
                ]
            if timed:
                options = [
                    (score + _moment_delta(path, current, song, progress, arc, energy_arc), song)
                    for score, song in options
                ]
            if rng is not None:
                options = [
                    (score + float(rng.normal(0.0, FRESHNESS)), song) for score, song in options
                ]
            options.sort(key=lambda item: -item[0])
            prev_move = path[-1].transition
            move_streak = 0
            if prev_move is not None:
                for item in reversed(path):
                    if item.transition == prev_move:
                        move_streak += 1
                    else:
                        break
            kept = 0
            for looked, (score, song) in enumerate(options):
                if kept == CHECK_PER_STEP or (kept and looked >= LOOK_PER_STEP):
                    break
                chords = memory.chords_line_up(current.id, song.id)
                move = _best_move(
                    current,
                    song,
                    allowed,
                    cues,
                    prev_move=prev_move,
                    move_streak=move_streak,
                    chords=chords,
                )
                if move is None:
                    # this mix's favourite moves don't fit here, which beats stopping the mix short
                    move = _best_move(
                        current,
                        song,
                        None,
                        cues,
                        prev_move=prev_move,
                        move_streak=move_streak,
                        chords=chords,
                    )
                    score -= OFF_MENU_PENALTY
                if move is None:
                    continue
                kept += 1
                reason = _reason(current, song, move, end_id, links, memory)
                expanded.append(
                    (
                        total + score + 0.2 * move.score,
                        [*path, PlannedSong(song, move.recipe.name, reason)],
                    )
                )
        if not expanded:
            break
        expanded.sort(key=lambda item: -item[0])
        beams = expanded[:width]

    def move_between(a: SongInfo, song: SongInfo) -> PlannedSong | None:
        chords = memory.chords_line_up(a.id, song.id)
        move = _best_move(a, song, allowed, cues, chords=chords) or _best_move(
            a, song, None, cues, chords=chords
        )
        if move is None:
            return None
        return PlannedSong(song, move.recipe.name, _reason(a, song, move, end_id, links, memory))

    result = beams[0][1]
    if end_id is not None and result[-1].song.id != end_id:
        raise ValueError(
            "Could not find a playable route to your destination. "
            "Try a different start song or mix length."
        )
    return best_order(result, pair_score, move_between, separation, keep_last=end_id is not None)


def best_order(
    path: list[PlannedSong],
    pair_score: Callable[[SongInfo, SongInfo, float], float],
    move_between: Callable[[SongInfo, SongInfo], PlannedSong | None],
    separation: int,
    keep_last: bool = False,
) -> list[PlannedSong]:
    """Take a finished plan and try it in other orders, keeping any that hands over better. The
    search above only looks a step or two ahead, so it can walk into a bad pairing that a simple
    swap would have avoided. The first song stays where it is, since someone may have chosen it,
    and so does the last if it's the destination someone asked for."""
    songs = [item.song for item in path]
    count = len(songs)
    movable = count - 1 if keep_last else count

    def total(order: list[SongInfo]) -> float:
        last = max(count - 1, 1)
        return sum(pair_score(order[i - 1], order[i], i / last) for i in range(1, count))

    def allowed(order: list[SongInfo]) -> bool:
        for i, song in enumerate(order):
            for other in order[max(i - separation, 0) : i]:
                if _artist(other) == _artist(song):
                    return False
        return True

    best = total(songs)
    for _ in range(ORDER_PASSES):
        improved = False
        for i in range(1, movable - 1):
            for j in range(i + 1, min(i + ORDER_REACH, movable)):
                order = list(songs)
                order[i], order[j] = order[j], order[i]
                score = total(order)
                if score > best + ORDER_MUST_GAIN and allowed(order):
                    linked = [move_between(x, y) for x, y in zip(order, order[1:], strict=False)]
                    if all(linked):
                        songs, best, improved = order, score, True
        if not improved:
            break
    if songs == [item.song for item in path]:
        return path
    return [path[0], *[move_between(x, y) for x, y in zip(songs, songs[1:], strict=False)]]


def suggest_next(
    current: SongInfo,
    songs: list[SongInfo],
    exclude: set[int],
    avoid_artists: set[str],
    direction: int = 0,
    avoid: int | None = None,
    after: SongInfo | None = None,
    belongs: dict[int, float] | None = None,
    memory: SeamMemory | None = None,
) -> SongInfo | None:
    """The best song to follow this one, for one tap of "bigger", "calmer" or "something else".

    `direction` is 1 for more energy, -1 for less, 0 for no preference. `avoid` is the song being
    replaced, whose energy sets what "bigger" and "calmer" are measured against. `after` is the song
    it has to hand over to, and `belongs` says which songs suit the mix.
    """
    space = TimbreSpace.fit(songs)
    energies = np.array([song.energy for song in songs])
    energy_range = (float(energies.min()), float(energies.max()))
    baseline = next((song.energy for song in songs if song.id == avoid), current.energy)
    riders = _Riders()
    belongs = belongs or {}
    memory = memory or SeamMemory()
    options = []
    for song in songs:
        if song.id in exclude or song.id == current.id or _artist(song) in avoid_artists:
            continue
        if direction and (song.energy - baseline) * direction <= 0:
            continue
        score = _quick_score(
            current,
            song,
            0.5,
            energy_range,
            space,
            set(),
            keys_count=memory.keys_count(current.id, song.id),
        )
        score += HANDOFF_WEIGHT * handoff_quality(current, song, riders)
        score += MEMORY_WEIGHT * what_is_known(current, song, memory)
        score += CHORDS_PULL * memory.chords_pull(current.id, song.id)
        score += memory.song_lift(song.id)
        if after is not None:
            score += HANDOFF_WEIGHT * handoff_quality(song, after, riders)
            score += MEMORY_WEIGHT * what_is_known(song, after, memory)
            score += CHORDS_PULL * memory.chords_pull(song.id, after.id)
        options.append((score + BELONGING * belongs.get(song.id, 0.0), song))
    options.sort(key=lambda item: -item[0])
    cues = _Cues()
    for _, song in options[: CHECK_PER_STEP * 4]:
        if _best_move(current, song, None, cues) is not None:
            return song
    return None


@dataclass(frozen=True)
class Suggestion:
    song: SongInfo
    score: float
    reason: str


def _why_it_fits(
    a: SongInfo,
    b: SongInfo,
    space: TimbreSpace | None,
    shares: str | None,
    riders: _Riders,
    memory: SeamMemory,
) -> str:
    """What a person will hear if they pick this, in words they can check by ear. Never a score."""
    known = memory.best_known(a.id, b.id)
    if known is not None:
        move, how = known
        words = MOVE_NAMES.get(move, move.replace("_", " "))
        if how == "liked":
            return f"You rated this {words} Good"
        if how == "disliked":
            return f"You rated this {words} Bad"
        return f"Already tried: a clean {words}"
    if memory.chords_pull(a.id, b.id):
        return "You said their chords line up"
    if shares:
        return f"Shares “{shares}”"
    if can_ride(a, b, riders):
        return "A voice can ride across"
    raw = abs(a.bpm / b.bpm - 1.0)
    gap = folded_gap(a, b)
    if gap > 0.3:
        return "A big tempo jump, so an echo"
    if gap > BLEND_MAX_GAP:
        return "An echo or a cut carries it"
    first = "Same pulse at half or double time" if raw > BLEND_MAX_GAP else None
    parts = [first or ("Same tempo" if gap <= 0.02 else "Close tempo")]
    # keys aren't offered as a reason for two songs the member said don't line up
    distance = camelot_distance(a.camelot, b.camelot) if memory.keys_count(a.id, b.id) else None
    if distance == 0:
        parts.append("same key")
    elif distance == 1:
        parts.append("matching key")
    timbre = space.distance(a, b) if space is not None else None
    if timbre is not None and timbre < 0.8:
        parts.append("similar sound")
    return ", ".join(parts)


def _suits_the_mix(song: SongInfo, around: list[SongInfo], energy_range: tuple) -> float:
    """How well a song sits with the rest of the mix it would join, 0 to 1."""
    if not around:
        return 0.0
    low, high = energy_range
    level = abs(song.energy - float(np.mean([item.energy for item in around])))
    energy = 1.0 - min(level / max(high - low, 1e-6), 1.0)
    bpm = float(np.median([item.bpm for item in around]))
    tempo = max(0.0, 1.0 - abs(song.bpm / bpm - 1.0) / 0.25)
    family = sum(item.family == song.family for item in around) / len(around)
    return (energy + tempo + family) / 3.0


def rank_candidates(
    before: SongInfo | None,
    after: SongInfo | None,
    songs: list[SongInfo],
    exclude: set[int],
    shares: dict[tuple[int, int], str] | None = None,
    around: list[SongInfo] | None = None,
    belongs: dict[int, float] | None = None,
    nearby_artists: set[str] | None = None,
    memory: SeamMemory | None = None,
) -> list[Suggestion]:
    """Every song, best first, for a place in a mix between `before` and `after`. The best song can
    hand over well on both sides and suits the mix it's joining, so it's judged the way a mix is
    built. `around` is the rest of the mix, `belongs` says which songs suit it, and `nearby_artists`
    are the artists just either side. `memory` is what past renders and ratings found, which
    counts for more than any prediction."""
    memory = memory or SeamMemory()
    shares = shares or {}
    around = around or []
    belongs = belongs or {}
    nearby_artists = nearby_artists or set()
    space = TimbreSpace.fit(songs)
    energies = np.array([song.energy for song in songs]) if songs else np.zeros(1)
    energy_range = (float(energies.min()), float(energies.max()))
    riders = _Riders()
    ranked: list[Suggestion] = []
    links = set(shares)
    for song in songs:
        if song.id in exclude:
            continue
        scores = []
        if before is not None:
            scores.append(
                _quick_score(
                    before,
                    song,
                    0.5,
                    energy_range,
                    space,
                    links,
                    keys_count=memory.keys_count(before.id, song.id),
                )
                + HANDOFF_WEIGHT * handoff_quality(before, song, riders)
                + MEMORY_WEIGHT * what_is_known(before, song, memory)
                + CHORDS_PULL * memory.chords_pull(before.id, song.id)
            )
        if after is not None:
            scores.append(
                _quick_score(
                    song,
                    after,
                    0.5,
                    energy_range,
                    space,
                    links,
                    keys_count=memory.keys_count(song.id, after.id),
                )
                + HANDOFF_WEIGHT * handoff_quality(song, after, riders)
                + MEMORY_WEIGHT * what_is_known(song, after, memory)
                + CHORDS_PULL * memory.chords_pull(song.id, after.id)
            )
        score = float(np.mean(scores)) if scores else 0.0
        score += BELONGING * belongs.get(song.id, 0.0)
        score += MIX_FIT_WEIGHT * _suits_the_mix(song, around, energy_range)
        # the member's taste (favourites, listening, rooms), as plan_set and suggest_next use it
        score += memory.song_lift(song.id)
        reference = before or after
        if reference is not None and _artist(reference) == _artist(song):
            score -= SAME_ARTIST_COST
        if _artist(song) in nearby_artists:
            score -= SAME_ARTIST_COST
        phrase = shares.get((before.id, song.id)) if before is not None else None
        if before is not None:
            reason = _why_it_fits(before, song, space, phrase, riders, memory)
        elif after is not None:
            reason = _why_it_fits(song, after, space, None, riders, memory)
        else:
            reason = ""
        ranked.append(Suggestion(song, score, reason))
    ranked.sort(key=lambda item: -item.score)
    return ranked
