"""The exhaustive sweep for one song against many at once, with the Desktop's answer for each pair.

`discovery.sweep` compares two songs at a time through `audio_links([a, b], 2)`: it normalises
both songs' bar chroma, finds every usable eight-bar window, and scores each window of one against
each window of the other under all twelve transpositions (`sequence.harmonic_sequence`). That is
about 12 ms a pair, and a Cloud library of a few thousand songs is millions of pairs. This module
does the per-song part once (`sheet`) and scores one song's windows against every other song's in
a few large matrix products (`links_against`), keeping for each pair exactly what `audio_links`
keeps for it:

- the ordered sequence with the same bars, transposition, similarity and seconds, from the first
  transposition and the first window pair (A's window first) that reach the best score, as
  `harmonic_sequence` picks them;
- the tonal-profile cousin, from the same whole-song mean chroma and the same dot products;
- nothing for two songs by the same artist; song A is always the lower id;
- only the key moves `chord_index.vocal_safe_shift` allows, as `harmonic_sequence` tries them:
  3 semitones only where B's shared bars are known to have no singing (`Sheet.quiet`).

Scores are the same sums taken in another order, so a score can differ from the pair-at-a-time
one in its last digits (about 1e-15); tests/test_harmonic_sweep_many.py holds the two to the same
links. numpy only, so the Cloud API can import it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np

from selecta.analysis.song import SongInfo
from selecta.discovery.chord_index import (
    QUIET_SAFE,
    SUNG_SAFE,
    VOCAL_FREE,
    link_rank,
    quiet_bars,
    window_quiet,
)

BARS = 8
"""`harmonic_sequence`'s window, in bars."""
FLOOR = 0.93
"""A sequence must score above this (`harmonic_sequence`'s starting best score)."""
COUSIN = 0.93
"""A tonal-profile cousin must score above this (`audio_links`)."""
WIDTH = BARS * 12
MARGIN = 1e-3
"""How far below `FLOOR` the float32 look still works a pair out in float64: float32 sums of 96
products of numbers at most 1 are off by about 1e-6."""
MAY_MOVE = sorted(QUIET_SAFE)
"""The ways of rolling one song worth a closer look: a key move a suggestion may use at all."""
COLUMNS = 4000
"""Windows of the other songs scored in one product: a song's twelve rolled copies (about 1,200
windows) by this many columns is about 20 MB in float32, whatever the library's size."""

Found = tuple[int, int, str, dict, float]
"""(song A, song B, kind, payload, score): a link as `audio_links` hands it to `keep`."""


@dataclass(frozen=True)
class Sheet:
    """One song's chroma, prepared once for every comparison it is part of."""

    id: int
    artist: str
    duration: float
    bar_times: np.ndarray
    chroma: np.ndarray
    """The bar chroma as stored (float32): a few kB, so thousands of sheets can be kept."""
    starts: np.ndarray
    """The first bar of each window `harmonic_sequence` would keep, in order."""
    profile: np.ndarray
    """The whole-song mean chroma, normalised as `audio_links` does (`pa`)."""
    bpm: float | None = None
    beats_per_bar: int = 4
    quiet: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=bool))
    """For each bar, whether it is known to have no singing (`chord_index.quiet_bars`)."""
    _unit_cache: np.ndarray | None = field(default=None, init=False, repr=False, compare=False)

    @property
    def windows(self) -> np.ndarray:
        """The kept windows, flattened bar by bar to 96 numbers (float64), reusing cached
        unit-normalised chroma so repeated sweeps skip redundant float64 normalisations."""
        if not self.starts.size:
            return np.zeros((0, WIDTH))
        unit = self._unit_cache
        if unit is None:
            unit = _unit(self.chroma)
            object.__setattr__(self, "_unit_cache", unit)
        index = self.starts[:, None] + np.arange(BARS)[None, :]
        return unit[index].reshape(self.starts.size, WIDTH)

    @property
    def quiet_windows(self) -> np.ndarray:
        """For each kept window, whether all its bars are known to have no singing."""
        return window_quiet(self.quiet, self.starts, BARS)


def _artist(name: str | None) -> str:
    from selecta.lyrics.lrclib import clean_artist

    return clean_artist(name).casefold()


def _unit(chroma: np.ndarray) -> np.ndarray:
    """`harmonic_sequence`'s normalised bars: each bar divided by its length (at least 1e-9)."""
    values = np.asarray(chroma, dtype=float)
    norms = np.linalg.norm(values, axis=1, keepdims=True)
    return values / np.maximum(norms, 1e-9)


def _kept(values: np.ndarray) -> np.ndarray:
    """The window starts `harmonic_sequence.windows` keeps: no near-silent bar, not stationary."""
    count = len(values) - BARS + 1
    rows = np.linalg.norm(values, axis=1)
    quiet = np.lib.stride_tricks.sliding_window_view(rows < 0.5, BARS).any(axis=1)
    steps = np.sum(np.diff(values, axis=0) ** 2, axis=1)
    moving = np.lib.stride_tricks.sliding_window_view(steps, BARS - 1).mean(axis=1)
    return np.flatnonzero(~quiet[:count] & ~(moving[:count] < 0.05))


def sheet(song: SongInfo) -> Sheet | None:
    """A song prepared for comparing, or None when it has no bar chroma (the sweep skips it)."""
    if song.chroma_bars is None:
        return None
    raw = song.chroma_bars
    # audio_links: `pa = a.chroma_bars.mean(axis=0); pa /= np.linalg.norm(pa) + 1e-9`
    profile = raw.mean(axis=0)
    profile /= np.linalg.norm(profile) + 1e-9
    starts = np.zeros(0, dtype=np.int64)
    values = np.asarray(raw, dtype=float)
    shaped = values.ndim == 2 and values.shape[1] == 12 and len(values) >= BARS
    if shaped and np.isfinite(values).all():
        starts = _kept(_unit(raw))
    return Sheet(
        id=int(song.id),
        artist=_artist(song.artist),
        duration=float(song.duration),
        bar_times=np.asarray(song.bar_times),
        chroma=raw,
        starts=starts,
        profile=profile,
        bpm=float(song.bpm) if getattr(song, "bpm", None) else None,
        beats_per_bar=int(getattr(song, "beats_per_bar", 4) or 4),
        quiet=quiet_bars(song),
    )


def _rolled(windows: np.ndarray, shift: int) -> np.ndarray:
    """Each bar's twelve pitch classes rolled by `shift`, as `np.roll(stack, shift, axis=2)`."""
    return np.roll(windows.reshape(len(windows), BARS, 12), shift, axis=2).reshape(len(windows), -1)


def _sequence(a: Sheet, b: Sheet, matrix: np.ndarray, shift: int) -> dict:
    """`harmonic_sequence`'s answer from its winning score matrix (A's windows by B's)."""
    a_index, b_index = np.unravel_index(np.argmax(matrix), matrix.shape)
    found = {
        "a_bar": int(a.starts[a_index]),
        "b_bar": int(b.starts[b_index]),
        "bars": BARS,
        "transpose": int(shift),
        "similarity": float(matrix[a_index, b_index]),
        "method": "ordered_bar_chroma",
        "reason": (
            "An ordered harmonic sequence matches; melody and stem compatibility remain unverified."
        ),
    }
    if shift not in SUNG_SAFE:
        found[VOCAL_FREE] = True
    return found


def _placed(sequence: dict | None, a: Sheet, b: Sheet) -> dict | None:
    """`audio_links`' seconds for a sequence, or None when a window starts past the bar times."""
    if sequence is None:
        return None
    if sequence["a_bar"] >= len(a.bar_times) or sequence["b_bar"] >= len(b.bar_times):
        return None
    sequence["a_at"] = float(a.bar_times[sequence["a_bar"]])
    sequence["b_at"] = float(b.bar_times[sequence["b_bar"]])
    for prefix, song in (("a", a), ("b", b)):
        end_bar = sequence[f"{prefix}_bar"] + sequence["bars"]
        sequence[f"{prefix}_end"] = float(
            song.bar_times[end_bar] if end_bar < len(song.bar_times) else song.duration
        )
    return sequence


def _cousin(a: Sheet, b: Sheet) -> tuple[dict, float] | None:
    """`audio_links`' tonal-profile cousin, computed exactly as it computes it."""
    rotations = [float(np.dot(a.profile, np.roll(b.profile, shift))) for shift in range(12)]
    similarity = max(rotations)
    if not similarity > COUSIN:
        return None
    payload = {
        "transpose": rotations.index(similarity),
        "method": "whole_track_mean_chroma",
        "reason": (
            "Their average pitch-class profiles are similar; note order is "
            "not compared, so this is not a same-melody claim."
        ),
    }
    return payload, similarity


def _best_scores(rolled: np.ndarray, others: Sequence[Sheet]) -> dict[int, np.ndarray]:
    """For each other song with windows, its best window score under each of the twelve ways of
    rolling one song: `rolled` is the twelve rolled copies of that song's windows stacked (way k
    first, `roll(one, -k)`), and the scores are one product with a group of other songs' windows
    at a time, at most `COLUMNS` of them, so memory stays small whatever the library's size."""
    best: dict[int, np.ndarray] = {}
    group: list[tuple[Sheet, np.ndarray]] = []
    width = 0
    rows = len(rolled) // 12

    def score() -> None:
        stacked = np.concatenate([windows for _, windows in group]).astype(rolled.dtype)
        edges = np.cumsum([0, *(len(windows) for _, windows in group)])[:-1]
        scores = (rolled @ stacked.T).reshape(12, rows, -1).max(axis=1)
        tops = np.maximum.reduceat(scores, edges, axis=1)
        for column, (other, _) in enumerate(group):
            best[other.id] = tops[:, column]

    for other in others:
        if not other.starts.size:
            continue
        if group and width + len(other.starts) > COLUMNS:
            score()
            group, width = [], 0
        group.append((other, other.windows))
        width += len(other.starts)
    if group:
        score()
    return best


def _cousin_candidates(one: Sheet, others: Sequence[Sheet]) -> set[int]:
    """The other songs whose best profile rotation against `one` may pass `COUSIN`: a quick look
    at all of them at once, with a margin, before `_cousin` works each one out exactly. The best
    rotation is the same whichever song is A."""
    if not others:
        return set()
    circle = np.stack([np.roll(one.profile, -shift) for shift in range(12)]).astype(float)
    profiles = np.stack([other.profile for other in others]).astype(float)
    near = (profiles @ circle.T).max(axis=1) > COUSIN - 1e-3
    return {other.id for other, close in zip(others, near, strict=True) if close}


def links_against(
    one: Sheet, others: Sequence[Sheet], *, cousins: bool = True
) -> list[tuple[int, int, list[Found]]]:
    """Every pair of `one` with each of `others` as `sweep` would compare it: (song A, song B,
    the links `audio_links([a, b], 2)` finds), song A the lower id, one entry per pair compared
    (an empty list when nothing matched). Two songs by the same artist are compared and find
    nothing, as there. `cousins=False` leaves the tonal-profile cousins out, which nothing
    reads in Cloud."""
    others = [other for other in others if other.id != one.id]
    mine = one.windows
    rolled = [_rolled(mine, -k) for k in range(12)] if len(mine) else []
    # a quick look in float32 finds the pairs that may pass; each is then worked out in float64
    best = _best_scores(np.concatenate(rolled).astype(np.float32), others) if rolled else {}
    near_profiles = _cousin_candidates(one, others) if cousins else set()
    compared: list[tuple[int, int, list[Found]]] = []
    for other in others:
        a, b = (one, other) if one.id < other.id else (other, one)
        found: list[Found] = []
        compared.append((a.id, b.id, found))
        if a.artist == b.artist:
            continue
        sequence = None
        near = best.get(other.id)
        if near is not None and near[MAY_MOVE].max() / BARS > FLOOR - MARGIN:
            theirs = other.windows.T
            quiet = b.quiet_windows
            # the score under transposition s of B (harmonic_sequence's `shift`): with `one` as
            # A it is rolled[s]; with `one` as B it is rolled[-s], read the other way round
            matrices: dict[int, np.ndarray] = {}
            tops = np.full(12, -np.inf)
            for shift in range(12):
                if shift not in QUIET_SAFE or (shift not in SUNG_SAFE and not quiet.any()):
                    continue
                matrix = (rolled[shift if one is a else (-shift) % 12] @ theirs) / BARS
                if shift not in SUNG_SAFE:
                    # 3 semitones only onto B's windows known to have no singing
                    if one is a:
                        matrix[:, ~quiet] = -np.inf
                    else:
                        matrix[~quiet, :] = -np.inf
                matrices[shift] = matrix
                tops[shift] = matrix.max()
            # strictly above the floor, and the first transposition reaching the best, as there
            shift = int(np.argmax(tops))
            if tops[shift] > FLOOR:
                matrix = matrices[shift]
                sequence = _sequence(a, b, matrix if one is a else matrix.T, shift)
        sequence = _placed(sequence, a, b)
        if sequence is not None:
            found.append(
                (a.id, b.id, "harmonic_sequence_candidate", sequence, sequence["similarity"])
            )
        cousin = _cousin(a, b) if other.id in near_profiles else None
        if cousin is not None:
            found.append((a.id, b.id, "tonal_profile_cousin", cousin[0], cousin[1]))
    return compared


def best_links(one: Sheet, others: Sequence[Sheet], most: int) -> list[Found]:
    """`one`'s ordered sequences with `others` (no cousins), at most `most`, those that play best
    first (`chord_index.link_rank`: as recorded, then the smallest move and the closest tempo).
    What the account's sweep keeps for a song, whether `others` is every swept song or the
    partners the chord index retrieved for it."""
    bpms = {other.id: other.bpm for other in others}
    bpms[one.id] = one.bpm
    found = [link for _, _, pair in links_against(one, others, cousins=False) for link in pair]
    found.sort(key=lambda link: -link_rank(link[3], link[4], bpms.get(link[0]), bpms.get(link[1])))
    return found[:most]


__all__ = ["BARS", "COLUMNS", "Found", "Sheet", "best_links", "links_against", "sheet"]
