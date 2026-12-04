"""Song edits (`planner.song_edits`): a song played as spans of itself between its two seams.

A DJ rarely plays a whole record. Between the seam that brought a song in and the seam that takes
it out, an edit drops a weak verse or a repeated chorus, or loops a beat-only groove, so the song
plays about as long as its kind of music wants. The research behind every number here is in
docs/research/dj-craft-2.md ("Song edits"):

- cuts land on downbeats only, and each one needs at least a bar of matching material on both
  sides: the bar before the cut sounds like the bar before the landing, and the bar landed on
  like the bar that would have come next (`MATCH`, the same bar likeness the section finder
  uses: mean-centred MFCC and chroma, `analysis.features._similarity`); a cut also keeps its place
  in the 8-bar phrase;
- a skip never lands in a section with the label or the repeat group just played (no chorus into
  chorus), and never cuts out the last chorus before the exit or a sung third verse (sing-alongs);
- a jump backwards (a loop) costs more than one forward;
- nothing is cut within `DROP_GUARD_BARS` after a drop lands;
- at least `MIN_PLAYED_S` of the song is kept, and every span is at least `MIN_SPAN_BARS` long;
- how long the song plays between its seams aims at its family's length (`TARGETS`): hip-hop a
  hook and one verse, R&B and afrobeats a couple of minutes, house and amapiano long; a family
  the research names no length for is edited only when it runs very long, and never looped;
- a groove loop repeats a beat-only phrase of 8 or 16 bars whose halves differ, so something
  changes at least every 8 bars, adding at most `LOOP_MOST_BARS`;
- the length aimed at moves away from the songs just played (`recent`, up to ten), so a mix does
  not play every song for the same time.

`plan_edits(song, entered, leave)` reads only facts and returns a `PlayMap` or None (no edit is
better than a weak one). `entered` is where the seam into the song hands over (its
`b_source_end`, 0 for a mix's first song) and `leave` where the seam out of it starts (its
`a_source_start`, the song's length for the last song): every span lies between the two, so a
seam is never touched. The same call with the same cues gives the same map, so an export
(`render.edited_native`, `hosted_timeline`) plays exactly what the browser played
(`web/src/engine/playMap.ts`).
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from selecta import flags
from selecta.analysis.song import SongInfo

FLAG = "planner.song_edits"
MATCH = 0.6
"""Bar likeness (-1 to 1) both sides of a cut need. Sections of one repeat group average 0.45
(`analysis.features._group_repeats`); a single bar that stands in for another needs more."""
CHANGE = 0.9
"""A loop's two halves must be less alike than this, bar for bar, so the loop moves."""
MIN_PLAYED_S = 30.0
MIN_SPAN_BARS = 4
DROP_GUARD_BARS = 8
MAX_JOINS = 3
LOOP_MOST_BARS = 32
LOOP_UNITS = (8, 16)
BEAT_ONLY = 0.3
"""A bar sings below this vocal activity: a beat-only bar, which a loop may repeat."""
SING_ALONG = 0.5
"""A section whose bars sing at least this much on average is sung through."""
JOIN_COST = 0.12
BACKWARD_COST = 0.25
LOOSE_MATCH_COST = 0.3
"""Taken off for a match at `MATCH`, nothing for a perfect one, in between in proportion."""
VARIETY_COST = 0.15
VARIETY_NEAR_S = 12.0
MIN_GAIN = 0.1
"""An edit must beat playing the song straight by this much, or the song plays straight."""
RECENT_MOST = 10

TARGETS: dict[str, tuple[float, float]] = {
    "hiphop": (45.0, 80.0),
    "rnb": (90.0, 150.0),
    "afro": (90.0, 150.0),
    "dance": (180.0, 300.0),
}
"""Seconds a song of each family plays between its seams (docs/research/dj-craft-2.md)."""
AMAPIANO = (180.0, 300.0)
CAREFUL = (0.0, 270.0)
"""A family the research gives no length for: only a song that runs past four and a half minutes
between its seams is shortened, with one skip, and nothing is looped."""
_AMAPIANO = re.compile(r"amapiano|gqom|log drum", re.IGNORECASE)


@dataclass(frozen=True)
class Join:
    """One cut: the span before it ends on `from_bar`'s downbeat and the next span starts on
    `to_bar`'s. `kind` is `skip` (forward) or `loop` (back)."""

    kind: str
    from_bar: int
    to_bar: int
    match: float


@dataclass(frozen=True)
class PlayMap:
    """The song between its seams as spans of source seconds, in the order they play. The first
    starts at `entered` and the last ends at `leave`; outside them the song plays as recorded."""

    spans: tuple[tuple[float, float], ...]
    joins: tuple[Join, ...] = field(default_factory=tuple)

    @property
    def heard(self) -> float:
        """Seconds the spans play for, from `entered` to `leave`."""
        return float(sum(end - start for start, end in self.spans))

    def to_json(self) -> dict[str, Any]:
        return {
            "spans": [[round(start, 6), round(end, 6)] for start, end in self.spans],
            "joins": [
                {
                    "kind": j.kind,
                    "from_bar": j.from_bar,
                    "to_bar": j.to_bar,
                    "match": round(j.match, 3),
                }
                for j in self.joins
            ],
            "heard": round(self.heard, 3),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> PlayMap:
        spans = tuple((float(a), float(b)) for a, b in data["spans"])
        joins = tuple(
            Join(str(j["kind"]), int(j["from_bar"]), int(j["to_bar"]), float(j["match"]))
            for j in data.get("joins") or ()
        )
        return cls(spans, joins)


def on() -> bool:
    return flags.on(FLAG)


def target(song: SongInfo) -> tuple[float, float, bool]:
    """The seconds this song should play between its seams, and whether its family is one the
    research names (False: the careful rule)."""
    if song.genre and _AMAPIANO.search(song.genre):
        return (*AMAPIANO, True)
    found = TARGETS.get(song.family)
    if found is None:
        return (*CAREFUL, False)
    return (*found, True)


def similarity(song: SongInfo) -> np.ndarray | None:
    """Bar likeness, -1 to 1: half timbre (MFCC 1 to 13), half harmony (chroma), each centred on
    the song's own mean, as the section finder compares bars."""
    if song.chroma_bars is None or song.mfcc_bars is None:
        return None
    chroma = np.asarray(song.chroma_bars, dtype=np.float64)
    mfcc = np.asarray(song.mfcc_bars, dtype=np.float64)
    if chroma.ndim != 2 or mfcc.ndim != 2 or mfcc.shape[1] < 14:
        return None
    bars = min(chroma.shape[0], mfcc.shape[0], int(song.bar_starts.size))
    if bars < 2 * MIN_SPAN_BARS:
        return None

    def unit(matrix: np.ndarray) -> np.ndarray:
        centred = matrix - matrix.mean(axis=0, keepdims=True)
        return centred / np.maximum(np.linalg.norm(centred, axis=1, keepdims=True), 1e-6)

    timbre = unit(mfcc[:bars, 1:14])
    harmony = unit(chroma[:bars])
    return 0.5 * (timbre @ timbre.T) + 0.5 * (harmony @ harmony.T)


@dataclass
class _Facts:
    """What one plan reads of the song, worked out once."""

    song: SongInfo
    times: np.ndarray
    like: np.ndarray
    entered: float
    leave: float
    bar_seconds: float
    drops: list[int]
    vocal: np.ndarray | None

    @property
    def bars(self) -> int:
        return int(self.like.shape[0])

    def time(self, bar: int) -> float:
        return float(self.times[bar])

    def section(self, bar: int) -> dict | None:
        return self.song.section_at(bar)

    def place(self, bar: int) -> int:
        """Where the bar falls in its 8-bar phrase, counted from its section's start."""
        section = self.section(bar)
        start = int(section["start_bar"]) if section is not None else 0
        return (bar - start) % 8

    def sings(self, bar: int) -> float | None:
        level = self.song.vocal_activity_at(bar)
        if level is not None:
            return level
        if self.vocal is not None and 0 <= bar < self.vocal.size:
            return float(self.vocal[bar])
        return None


def _grid(facts: _Facts) -> list[int]:
    """Downbeats a cut may use: section starts and every 4th bar of a section, at least a span
    inside the edited stretch on both sides."""
    first = int(np.searchsorted(facts.times, facts.entered - 1e-3))
    found: set[int] = set()
    for section in facts.song.sections:
        start, end = int(section["start_bar"]), int(section["end_bar"])
        for bar in range(start, end, 4):
            found.add(bar)
    for bar in list(found):
        if not (first + MIN_SPAN_BARS <= bar < facts.bars) or bar < 1:
            found.discard(bar)
            continue
        if facts.leave - facts.time(bar) < MIN_SPAN_BARS * facts.bar_seconds - 1e-3:
            found.discard(bar)
    return sorted(found)


def _match(facts: _Facts, cut: int, land: int) -> float:
    """How well a cut at `cut`'s downbeat lands on `land`'s: the lesser likeness of the two bars
    either side."""
    like = facts.like
    return float(min(like[cut - 1, land - 1], like[cut, land]))


def _mid_line(facts: _Facts, bar: int) -> bool:
    song = facts.song
    return bool(song.vocals_known and song.mid_line(facts.time(bar)))


def _after_drop(facts: _Facts, bar: int) -> bool:
    """Whether a cut here would leave a drop's first bars (or the drop itself) unheard."""
    return any(drop <= bar < drop + DROP_GUARD_BARS for drop in facts.drops)


def _protected(facts: _Facts, start: int, end: int) -> bool:
    """Whether skipping bars `[start, end)` would lose the last chorus before the exit or a sung
    third verse: the parts a crowd sings along to."""
    song = facts.song
    leave_bar = song.bar_at(facts.leave)
    choruses = [
        s for s in song.sections if s["label"] == "chorus" and s["end_bar"] <= leave_bar + 1
    ]
    last_chorus = max(choruses, key=lambda s: s["start_bar"]) if choruses else None
    seen: dict[int, int] = {}
    for section in song.sections:
        group = int(section.get("group", -1))
        seen[group] = seen.get(group, 0) + 1
        inside = start <= section["start_bar"] and section["end_bar"] <= end
        overlaps = section["start_bar"] < end and start < section["end_bar"]
        if section is last_chorus and overlaps:
            return True
        if not inside or seen[group] < 3 or section["label"] == "chorus":
            continue
        levels = [facts.sings(bar) for bar in range(section["start_bar"], section["end_bar"])]
        known = [level for level in levels if level is not None]
        if known and float(np.mean(known)) >= SING_ALONG:
            return True
    return False


def _same_part(facts: _Facts, cut: int, land: int) -> bool:
    """Whether the skip lands in a section with the label or repeat group of the one just played."""
    played, landed = facts.section(cut - 1), facts.section(land)
    if played is None or landed is None:
        return False
    if played["label"] == landed["label"]:
        return True
    return played.get("group") is not None and played.get("group") == landed.get("group")


def _beat_only(facts: _Facts, start: int, end: int) -> bool:
    levels = [facts.sings(bar) for bar in range(start, end)]
    if facts.song.instrumental:
        return True
    return all(level is not None and level < BEAT_ONLY for level in levels)


def _skips(facts: _Facts, spans: list[tuple[int, int]], grid: list[int]) -> list[tuple]:
    """Every forward cut inside one span: (span index, cut bar, landing bar, match)."""
    found = []
    for index, (lo, hi) in enumerate(spans):
        inside = [bar for bar in grid if lo + MIN_SPAN_BARS <= bar <= hi - MIN_SPAN_BARS]
        for cut in inside:
            if _after_drop(facts, cut) or _mid_line(facts, cut):
                continue
            for land in inside:
                if land - cut < 4 or facts.place(cut) != facts.place(land):
                    continue
                if _mid_line(facts, land) or _same_part(facts, cut, land):
                    continue
                if _protected(facts, cut, land):
                    continue
                match = _match(facts, cut, land)
                if match >= MATCH:
                    found.append((index, cut, land, match))
    return found


def _loops(facts: _Facts, spans: list[tuple[int, int]], grid: list[int]) -> list[tuple]:
    """Every groove loop inside one span: (span, loop start bar, unit bars, repeats, match)."""
    found = []
    like = facts.like
    for index, (lo, hi) in enumerate(spans):
        for start in grid:
            for unit in LOOP_UNITS:
                end = start + unit
                if start < lo + MIN_SPAN_BARS or end > hi - MIN_SPAN_BARS or end >= facts.bars:
                    continue
                section = facts.section(start)
                if section is None or end > int(section["end_bar"]):
                    continue
                if not _beat_only(facts, start, end) or _after_drop(facts, end):
                    continue
                half = unit // 2
                halves = [like[start + k, start + half + k] for k in range(half)]
                if float(min(halves)) >= CHANGE:
                    continue  # nothing changes inside the phrase: a loop of it would stand still
                match = _match(facts, end, start)
                if match < MATCH:
                    continue
                for repeats in (1, 2):
                    if unit * repeats <= LOOP_MOST_BARS:
                        found.append((index, start, unit, repeats, match))
    return found


def _score(
    heard: float, joins: Sequence[Join], aim: tuple[float, float], recent: Sequence[float]
) -> float:
    lo, hi = aim
    width = max(hi - lo, 30.0)
    fit = 0.0
    if heard < lo:
        fit = (lo - heard) / width
    elif heard > hi:
        fit = (heard - hi) / width
    cost = 0.0
    for join in joins:
        cost += JOIN_COST + LOOSE_MATCH_COST * (1.0 - join.match) / (1.0 - MATCH)
        if join.kind == "loop":
            cost += BACKWARD_COST
    near = max(
        (math.exp(-(((heard - length) / VARIETY_NEAR_S) ** 2)) for length in recent[-3:]),
        default=0.0,
    )
    return -(fit + cost + VARIETY_COST * near)


def _seconds(facts: _Facts, spans: list[tuple[int, int]]) -> list[tuple[float, float]]:
    """Bar spans as seconds; the first from `entered`, the last to `leave`."""
    out = []
    for index, (lo, hi) in enumerate(spans):
        start = facts.entered if index == 0 else facts.time(lo)
        end = facts.leave if index == len(spans) - 1 else facts.time(hi)
        out.append((start, end))
    return out


def plan_edits(
    song: SongInfo, entered: float, leave: float, recent: Sequence[float] = ()
) -> PlayMap | None:
    """The best edit of `song` between `entered` and `leave` (module notes), or None when the
    song should play straight. `recent`: how long the songs before it played between their seams,
    oldest first (the last `RECENT_MOST` count)."""
    if not on():
        return None
    entered, leave = float(entered), float(min(leave, song.duration))
    if not (0.0 <= entered < leave) or leave - entered < MIN_PLAYED_S:
        return None
    if song.beats_per_bar != 4 or not song.sections or song.bpm <= 0:
        return None
    like = similarity(song)
    if like is None:
        return None
    times = np.asarray(song.bar_times, dtype=np.float64)[: like.shape[0]]
    vocal = None if song.vocal_bars is None else np.asarray(song.vocal_bars, dtype=np.float64)
    facts = _Facts(
        song, times, like, entered, leave, 4 * song.period, list(song.drop_start_bars()), vocal
    )
    grid = _grid(facts)
    if len(grid) < 2:
        return None
    lo, hi, named = target(song)
    recent = [float(x) for x in recent if math.isfinite(float(x)) and x > 0][-RECENT_MOST:]
    aim = _aim(lo, hi, recent) if named else (lo, hi)
    most_joins = MAX_JOINS if named else 1
    first = int(np.searchsorted(facts.times, entered - 1e-3))
    last = int(np.searchsorted(facts.times, leave + 1e-3))
    spans: list[tuple[int, int]] = [(first, last)]
    joins: list[Join] = []
    straight = leave - entered
    best_score = _score(straight, (), aim, recent)
    heard = straight
    for _ in range(most_joins):
        choice = None
        # already short enough: nothing more is taken out
        skips = _skips(facts, spans, grid) if heard > aim[1] else []
        for index, cut, land, match in skips:
            gone = facts.time(land) - facts.time(cut)
            length = heard - gone
            if length < MIN_PLAYED_S:
                continue
            made = [*joins, Join("skip", cut, land, match)]
            score = _score(length, made, aim, recent)
            if choice is None or score > choice[0]:
                lo_bar, hi_bar = spans[index]
                choice = (score, index, [(lo_bar, cut), (land, hi_bar)], made, length)
        if named and heard < aim[0]:
            for index, start, unit, repeats, match in _loops(facts, spans, grid):
                end = start + unit
                added = repeats * (facts.time(end) - facts.time(start))
                length = heard + added
                made = [*joins, *[Join("loop", end, start, match)] * repeats]
                score = _score(length, made, aim, recent)
                if choice is None or score > choice[0]:
                    lo_bar, hi_bar = spans[index]
                    parts = [(lo_bar, end), *[(start, end)] * (repeats - 1), (start, hi_bar)]
                    choice = (score, index, parts, made, length)
        if choice is None or choice[0] <= best_score + (MIN_GAIN if not joins else 0.0):
            break
        best_score, index, parts, joins, heard = choice
        spans = [*spans[:index], *parts, *spans[index + 1 :]]
    if not joins:
        return None
    ordered = _ordered_joins(spans, joins)
    return PlayMap(tuple(_seconds(facts, spans)), tuple(ordered))


def _aim(lo: float, hi: float, recent: Sequence[float]) -> tuple[float, float]:
    """The family's range narrowed to the half furthest from the last song's length, so lengths
    vary across a mix; the whole range with nothing played before."""
    if not recent:
        return lo, hi
    middle = 0.5 * (lo + hi)
    last = recent[-1]
    return (middle, hi) if last < middle else (lo, middle)


def _ordered_joins(spans: list[tuple[int, int]], joins: list[Join]) -> list[Join]:
    """The joins in the order they play: one between each two spans, from the bars themselves."""
    by_bars = {(j.from_bar, j.to_bar): j for j in joins}
    out = []
    for (_, cut), (land, _) in zip(spans, spans[1:], strict=False):
        join = by_bars.get((cut, land))
        if join is None:
            join = Join("loop" if land < cut else "skip", cut, land, MATCH)
        out.append(join)
    return out


def body_lengths(maps: Sequence[PlayMap | None], straight: Sequence[float]) -> list[float]:
    """How long each song played between its seams: its map's length, or the straight length."""
    return [m.heard if m is not None else float(s) for m, s in zip(maps, straight, strict=True)]


class Recent:
    """How long the songs before played between their seams, newest last, as the browser keeps
    them (`web/src/engine/schedulerEdits.ts editMemory` and `askEdit`), so an export asks the
    planner exactly what playback asked: a song is asked about only when it plays at least
    `MIN_PLAYED_S` between its seams, is noted with how long it then played (its edit, or
    straight), and never hears about its own earlier plays."""

    def __init__(self) -> None:
        self._bodies: list[tuple[str, float]] = []

    def before(self, key: str) -> list[float]:
        """The lengths the planner hears for the song `key`: other songs', oldest first."""
        return [seconds for kept, seconds in self._bodies if kept != key][-RECENT_MOST:]

    def note(self, key: str, seconds: float) -> None:
        if self._bodies and self._bodies[-1][0] == key:
            self._bodies.pop()
        self._bodies.append((key, float(seconds)))
        del self._bodies[: max(0, len(self._bodies) - 2 * RECENT_MOST)]

    def ask(self, song: SongInfo, key: str, entered: float, leave: float) -> PlayMap | None:
        """The song's edit between its seams, as playback asks for it, noted for the next song."""
        if not leave - entered >= MIN_PLAYED_S:
            return None
        found = plan_edits(song, entered, leave, self.before(key))
        self.note(key, found.heard if found is not None else leave - entered)
        return found


__all__ = [
    "FLAG",
    "Join",
    "MATCH",
    "PlayMap",
    "Recent",
    "body_lengths",
    "on",
    "plan_edits",
    "similarity",
    "target",
]
