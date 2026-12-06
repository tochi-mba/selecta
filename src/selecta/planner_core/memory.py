"""What Selecta has learned from trying transitions.

A rendered seam costs minutes, and everything it finds out is worth keeping: which moves work
between which two songs and in which direction, where they landed, what fell short, and what the
listener thought. Each finished seam's record is kept in the seam history, which outlasts the render
cache. This reads those records into something a mix, a fallback or a suggestion can ask about, so
each starts from what's already known rather than finding it out again.
"""

from __future__ import annotations

import contextlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from selecta.analysis.key import camelot_distance
from selecta.analysis.song import SongInfo
from selecta.planner_core import variations
from selecta.planner_core.chord_answers import Lined, lined_from
from selecta.planner_core.fit import folded_gap

RULES_VERSION = 1
SHAPED_MOVES = {"stem_studio", "stem_arrange"}
"""Raise this when rendering changes enough that past failures no longer say what would happen now.
Ratings always count, since a person's opinion of a hand-over doesn't go out of date."""
WORD_TIMED_MOVES = {"word_blend", "word_exchange", "phrase_roll", "word_cut"}
VARIATION_SHARE = 0.5
"""How much of a rating of a seam made with a named variation (its record's `variations`) counts
toward its move. The whole of it counts toward the variation (`variation_taste`), so a disliked
variation is leant away from before the move is: a dragged backspin the listener disliked costs
dragged backspins twice what it costs every backspin."""

Attempt = tuple[int, int, str]


def _taste(good: float, bad: float) -> float:
    """Around 1. It starts as if two good and two bad had been heard, so a single rating nudges
    what's wanted rather than swinging it."""
    return 2.0 * (good + 2.0) / (good + bad + 4.0)


def _traits_of_pair(a: SongInfo, b: SongInfo) -> tuple[str, str]:
    gap = folded_gap(a, b)
    tempo = "tempo close" if gap <= 0.04 else "tempo near" if gap <= 0.08 else "tempo far"
    keys = "keys far" if camelot_distance(a.camelot, b.camelot) >= 5 else "keys fine"
    return tempo, keys


@dataclass
class SeamMemory:
    """Everything known so far. Every pair is one way round, because A into B says nothing about B
    into A: on the reels the same two songs rated differently each way."""

    failed: set[Attempt] = field(default_factory=set)
    clean: set[Attempt] = field(default_factory=set)
    warned: set[Attempt] = field(default_factory=set)
    liked: set[Attempt] = field(default_factory=set)
    disliked: set[Attempt] = field(default_factory=set)
    placements: dict[Attempt, tuple[int, int, int]] = field(default_factory=dict)
    timed: Counter[int] = field(default_factory=Counter)
    untimed: Counter[int] = field(default_factory=Counter)
    warned_songs: Counter[int] = field(default_factory=Counter)
    clean_songs: Counter[int] = field(default_factory=Counter)
    good_moves: Counter[str] = field(default_factory=Counter)
    bad_moves: Counter[str] = field(default_factory=Counter)
    # ratings of seams whose record names the variation of their move, by (move, variation name);
    # `good_moves` and `bad_moves` count them too
    good_variations: Counter[tuple[str, str]] = field(default_factory=Counter)
    bad_variations: Counter[tuple[str, str]] = field(default_factory=Counter)
    varied_good: Counter[str] = field(default_factory=Counter)
    varied_bad: Counter[str] = field(default_factory=Counter)
    crowd_good_moves: Counter[str] = field(default_factory=Counter)
    crowd_loved_pairs: dict[tuple[int, int], int] = field(default_factory=dict)
    # Unified Taste Graph per-song bounded priors (favourites, single-song crowd marks, affinity)
    song_priors: dict[int, float] = field(default_factory=dict)
    good_traits: Counter[str] = field(default_factory=Counter)
    bad_traits: Counter[str] = field(default_factory=Counter)
    liked_shapes: list[dict] = field(default_factory=list)
    disliked_shapes: list[dict] = field(default_factory=list)
    pair_shapes: dict[tuple[int, int], dict] = field(default_factory=dict)
    liked_arcs: list[list[float]] = field(default_factory=list)
    # the member's answers on Harmonic matches (planner_core.chord_answers), by the two songs,
    # lower id first, either way round: a yes keeps its link's song A and payload
    chords_yes: dict[tuple[int, int], tuple[int, Mapping]] = field(default_factory=dict)
    chords_no: set[tuple[int, int]] = field(default_factory=set)
    _pairs: dict[tuple[int, int], set[Attempt]] | None = field(default=None, repr=False)

    @classmethod
    def from_states(cls, states: Iterable[dict]) -> SeamMemory:
        found = cls()
        for state in states:
            found.learn(state)
        return found

    def learn(self, state: dict) -> None:
        """Take in one seam's record. Failures from older rendering rules don't count against a move
        now, except word timing, which hasn't changed."""
        request = state.get("request") or {}
        a, b = request.get("a"), request.get("b")
        if a is None or b is None:
            return
        self._pairs = None
        current = state.get("rules") == RULES_VERSION
        if request.get("leave_after") is not None:
            # failing only says there's no room that late in A, not that these two don't work
            if state.get("status") == "failed":
                return
            state = {**state, "tried": []}
        for attempt in state.get("tried") or []:
            if current or attempt["move"] in WORD_TIMED_MOVES:
                self.failed.add((a, b, attempt["move"]))
                if attempt.get("song") is not None:
                    self.untimed[attempt["song"]] += 1
        if state.get("status") == "failed":
            move = request.get("move")
            if current or move in WORD_TIMED_MOVES:
                self.failed.add((a, b, move))
                if state.get("untimed_song") is not None:
                    self.untimed[state["untimed_song"]] += 1
        if state.get("status") != "ready":
            return
        style = state.get("style")
        if not style:
            return  # a Seam Studio session is stems laid out, not a move that was tried
        attempt = (a, b, style)
        (self.clean if state.get("passed") else self.warned).add(attempt)
        (self.clean_songs if state.get("passed") else self.warned_songs).update((a, b))
        if style in WORD_TIMED_MOVES:
            self.timed.update((a, b))
        if state.get("exit_bar") is not None and state.get("entry_bar") is not None:
            self.placements[attempt] = (
                state["exit_bar"],
                state["entry_bar"],
                state.get("placed_bars") or 0,
            )
        varied = variations.recorded_name(state.get(variations.META_KEY), style)
        if state.get("rating") == "good":
            self.liked.add(attempt)
            self.good_moves[style] += 1
            if varied is not None:
                self.good_variations[(style, varied)] += 1
                self.varied_good[style] += 1
        elif state.get("rating") == "bad":
            self.disliked.add(attempt)
            self.bad_moves[style] += 1
            if varied is not None:
                self.bad_variations[(style, varied)] += 1
                self.varied_bad[style] += 1
        if style in SHAPED_MOVES:
            self._learn_shape(a, b, state)

    def _learn_shape(self, a: int, b: int, state: dict) -> None:
        """A rated shape is the clearest thing the listener can say. One they liked joins what
        Selecta arranges with, and one they made for this pair gets used for this pair. Rating a
        shape they made also counts for arranging in general, since it's the same kind of move."""
        rating = state.get("rating")
        raw = (state.get("request") or {}).get("shape") or state.get("shape_used")
        if rating not in {"good", "bad"} or not raw:
            return
        try:
            shape = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            return
        made_by_hand = state.get("style") == "stem_studio"
        if rating == "good":
            if shape not in self.liked_shapes:
                self.liked_shapes.append(shape)
            if state.get("arc"):
                self.liked_arcs.append(state["arc"])
            if made_by_hand:
                self.pair_shapes[(a, b)] = shape
                self.liked.add((a, b, "stem_arrange"))
                self.good_moves["stem_arrange"] += 1
        else:
            if shape not in self.disliked_shapes:
                self.disliked_shapes.append(shape)
            if made_by_hand:
                self.bad_moves["stem_arrange"] += 1

    def read_taste(self, library: Iterable[SongInfo]) -> SeamMemory:
        """Work out what the listener's ratings have in common, which needs the songs themselves."""
        songs = {song.id: song for song in library}
        for group, counted in ((self.liked, self.good_traits), (self.disliked, self.bad_traits)):
            for a, b, _ in group:
                if a in songs and b in songs:
                    counted.update(_traits_of_pair(songs[a], songs[b]))
        return self

    def learned_fit(self, a: SongInfo, b: SongInfo) -> float:
        """How the listener's ratings of other seams like this one lean, around 1."""
        tempo, keys = _traits_of_pair(a, b)
        return (
            _taste(self.good_traits[tempo], self.bad_traits[tempo])
            * _taste(self.good_traits[keys], self.bad_traits[keys])
        ) ** 0.5

    def can_time_words(self, song_id: int) -> bool:
        return self.timed[song_id] > 0 or self.untimed[song_id] == 0

    def learn_crowd_blends(self, pairs: Iterable[tuple[int, int, int]]) -> None:
        """Fold opt-in room guest blend reactions (`(song_a, song_b, rooms_count)`) into this
        account's memory. Capped per pair so one noisy party enriches the engine without overriding
        the host's own explicit ratings."""
        by_pair = self._by_pair()
        for a, b, rooms_count in pairs:
            if a <= 0 or b <= 0 or rooms_count <= 0:
                continue
            self.crowd_loved_pairs[(a, b)] = max(self.crowd_loved_pairs.get((a, b), 0), rooms_count)
            attempts = by_pair.get((a, b)) or set()
            if attempts & self.disliked:
                continue
            # Gently lift the move(s) that cleanly delivered a blend guests loved
            for attempt in attempts & self.clean:
                self.crowd_good_moves[attempt[2]] += min(rooms_count, 2)

    def learn_song_priors(self, priors: Mapping[int, float]) -> None:
        """Fold bounded per-song priors (favourites, crowd marks, listening affinity)."""
        for song_id, value in priors.items():
            clamped = max(-0.15, min(0.32, float(value)))
            if abs(clamped) >= 1e-4:
                self.song_priors[int(song_id)] = clamped

    def song_lift(self, song_id: int) -> float:
        """Per-song taste prior for beam and next-song scoring (0.0 when no taste prior exists)."""
        return float(self.song_priors.get(song_id, 0.0))

    def learn_chord_answers(self, answers: Iterable[tuple[int, int, str, Mapping]]) -> None:
        """Take in the member's answers on Harmonic matches, oldest link first: (song A, song B,
        approved or rejected, the link's payload). Two songs found again after their facts
        changed can hold two links, and the newer link's answer stands."""
        for a, b, verdict, payload in answers:
            pair = (min(a, b), max(a, b))
            if verdict == "approved":
                self.chords_yes[pair] = (a, payload)
                self.chords_no.discard(pair)
            elif verdict == "rejected":
                self.chords_no.add(pair)
                self.chords_yes.pop(pair, None)

    def chords_pull(self, a: int, b: int) -> float:
        """1 when the member said these two songs' chords line up, either way round, else 0."""
        return 1.0 if (min(a, b), max(a, b)) in self.chords_yes else 0.0

    def keys_count(self, a: int, b: int) -> bool:
        """False when the member said these two songs' chords don't line up: their keys then
        earn them nothing towards being put together."""
        return (min(a, b), max(a, b)) not in self.chords_no

    def chords_line_up(self, a: int, b: int) -> Lined | None:
        """The bars A and B share, A playing first, when the member said yes to them."""
        held = self.chords_yes.get((min(a, b), max(a, b)))
        if held is None:
            return None
        first, payload = held
        return lined_from(payload, outgoing_is_a=a == first)

    def taste(self, move: str) -> float:
        """How much the listener's ratings (and opt-in room guest reactions) favour this move,
        around 1. A rating of a seam made with a named variation counts `VARIATION_SHARE` of a
        rating here; the rest is the variation's (`variation_taste`)."""
        held = 1.0 - VARIATION_SHARE
        good = self.good_moves[move] - held * self.varied_good[move]
        return _taste(
            good + 0.5 * self.crowd_good_moves[move],
            self.bad_moves[move] - held * self.varied_bad[move],
        )

    def variation_taste(self, move: str, name: str) -> float:
        """How much the listener's ratings favour this variation of `move`, around 1."""
        return _taste(self.good_variations[(move, name)], self.bad_variations[(move, name)])

    def variation_tastes(self) -> dict[tuple[str, str], float]:
        """Every rated variation's taste, by (move, variation name)."""
        rated = sorted(set(self.good_variations) | set(self.bad_variations))
        return {key: round(self.variation_taste(*key), 4) for key in rated}

    def tasting(self) -> contextlib.AbstractContextManager[None]:
        """Inside it, the planner chooses each move's variation leaning by these ratings
        (`variations.tasting`): a studio sets it around the scripts it makes."""
        return variations.tasting(self.variation_tastes())

    def taste_map(self) -> dict[str, float]:
        """Learned move-preference multipliers for every move this account has feedback on."""
        moves = sorted(set(self.good_moves) | set(self.bad_moves) | set(self.crowd_good_moves))
        return {move: round(self.taste(move), 3) for move in moves}

    def move_factor(self, a: int, b: int, move: str) -> float:
        """How much more or less to want this move between these two, given what's known. Nought
        means it failed or the listener didn't like it, so it shouldn't be planned again."""
        attempt = (a, b, move)
        if attempt in self.disliked or attempt in self.failed:
            return 0.0
        if attempt in self.liked:
            known = 3.0
        elif attempt in self.clean:
            known = 1.5
        elif attempt in self.warned:
            known = 0.25
        else:
            known = 1.0
        return known * self.taste(move)

    def proven(self, a: int, b: int, move: str) -> bool:
        """Has this move already come out clean, or been liked, between these two?"""
        attempt = (a, b, move)
        if attempt in self.disliked:
            return False
        return attempt in self.clean or attempt in self.liked

    def pair_value(self, a: int, b: int) -> float:
        """What's known about this hand-over overall, from -1 to 1, or nought if nothing is."""
        attempts = self._by_pair().get((a, b))
        crowd_rooms = self.crowd_loved_pairs.get((a, b), 0)
        crowd_boost = min(0.6, 0.25 * crowd_rooms) if crowd_rooms > 0 else 0.0
        if not attempts:
            return crowd_boost
        if attempts & self.liked:
            return 1.0
        kept = attempts - self.disliked
        if kept & self.clean:
            return min(1.0, 0.5 + 0.5 * crowd_boost)
        if attempts & self.disliked:
            return -1.0
        if kept & self.warned:
            return min(0.6, 0.15 + 0.5 * crowd_boost)
        return -0.3

    def best_known(self, a: int, b: int) -> tuple[str, str] | None:
        """The move most worth mentioning between these two, and how it went."""
        attempts = sorted(self._by_pair().get((a, b), ()))
        kinds = ((self.liked, "liked"), (self.disliked, "disliked"), (self.clean, "clean"))
        for wanted, how in kinds:
            for attempt in attempts:
                if attempt in wanted:
                    return attempt[2], how
        return None

    def song_value(self, song_id: int) -> float:
        """How well this song tends to render, from -1 to 1. Past warnings cost it, clean takes
        earn it back, so a song isn't marked down for ever by one bad neighbour."""
        clean, warned = self.clean_songs[song_id], self.warned_songs[song_id]
        if not clean and not warned:
            return 0.0
        return (clean - 2.0 * warned) / (clean + 2.0 * warned + 1.0)

    def _by_pair(self) -> dict[tuple[int, int], set[Attempt]]:
        if self._pairs is None:
            self._pairs = {}
            for group in (self.failed, self.clean, self.warned, self.liked, self.disliked):
                for attempt in group:
                    self._pairs.setdefault(attempt[:2], set()).add(attempt)
        return self._pairs

    def summary(self) -> dict[str, int]:
        return {
            "tried": len(self.failed | self.clean | self.warned),
            "clean": len(self.clean),
            "warned": len(self.warned),
            "failed": len(self.failed),
            "liked": len(self.liked),
            "disliked": len(self.disliked),
            "crowd_blends": len(self.crowd_loved_pairs),
        }
