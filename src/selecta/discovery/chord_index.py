"""O(N) transposition-invariant chord-delta and tempo-bucketed harmonic index.

Each song's usable 8-bar (or 4-bar) chroma windows are quantized to major/minor triads via
`discovery.chords.read_chords`, then encoded as transposition-invariant interval deltas:
    delta[i] = ((root[i+1] - root[i]) % 12, minor[i], minor[i+1])

Because interval steps are identical under any pitch shift 0..11, two songs sharing a chord
progression in any key collide in the same exact 7-step bucket AND overlapping 4-bar fuzzy
sub-shingles (tolerating single-bar chroma noise). Candidate retrieval then filters by same
artist and folded tempo compatibility (`MAX_TEMPO_GAP`) and scores matches by musical quality,
so pairs as recorded and with small key moves rank ahead; a sweep only ever suggests the moves
`vocal_safe_shift` allows.
"""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from selecta.discovery.chords import read_chords

BARS = 8
SHINGLE_STEPS = 4
SHORT_STEPS = 3
"""Every 4-step and every 3-step run of chord steps in a window is a bucket too, so a shared run
whose chords read differently in a bar or two still collides somewhere. Measured with
tools/harmonic_index_recall.py on 700 made-up songs: the index's misses of planted shared runs
shared no bucket at all with 4-step shingles at the window's two edges; with these it found 97%
of them (92% before), for a fifth more partners a song."""
BUCKET_WEIGHTS = {"d7": 3.0, "d4": 1.0, "d3": 0.5}
"""How much a shared bucket counts towards ranking a partner, by how long a run it is."""
MAX_TEMPO_GAP = 0.16
"""The folded tempo gap past which the index retrieves no partner: twice the browser stretch's 8%,
because the full sweep keeps any tempo and only ranks a gap down (`musical_score`). Measured with
tools/harmonic_index_recall.py on 700 made-up songs: at 0.08 the index kept 78% of the full
sweep's 50 best links, at 0.16 94%, with no tempo limit 98% at twice the partners."""
VOCAL_SAFE_SEMITONES = 2
"""Largest pitch shift where sung vocals stay natural under formant preservation."""
INSTRUMENTAL_SAFE_SEMITONES = 3
"""Largest automatic pitch shift, allowed only when the moved song's shared bars are known to have
no singing in them (`quiet_bars`)."""
VOCAL_FREE = "vocal_free"
"""The payload key a suggestion moved 3 semitones carries: True when the moved song's shared bars
were known to have no singing when it was found. A listing only offers a 3-semitone move with it."""
QUIET_TOLERANCE_S = 0.15
"""Singing shorter than this in a bar is a lyric line's estimated edge, not a sung phrase."""
MAX_BUCKETS_PER_SONG = 400
"""Cap stored signature buckets per song so SQL signature rows stay compact (a few kB)."""


def signed_shift(transpose: int) -> int:
    """Fold a 0..11 pitch shift to signed semitones in [-5, +6]."""
    shift = int(transpose) % 12
    return shift - 12 if shift > 6 else shift


def vocal_safe_shift(semitones: int, *, vocal_free: bool = False) -> bool:
    """Whether a pitch shift may be suggested automatically (the one home of this rule; the
    planner's `chord_answers` and every sweep import it).

    0 semitones: always, and always first. 1 or 2: yes, the voice keeps its formants. 3: only when
    `vocal_free`, the moved song's shared bars known to have no singing; unknown counts as sung.
    4 to 6: never suggested. A pair the member already said yes to still plays as they heard it
    (`chord_answers.MOST_SEMITONES`); this rule is for new suggestions only.
    """
    distance = abs(signed_shift(semitones))
    limit = INSTRUMENTAL_SAFE_SEMITONES if vocal_free else VOCAL_SAFE_SEMITONES
    return distance <= limit


def allowed_shifts(vocal_free: bool) -> frozenset[int]:
    """The transpositions (0..11, as `harmonic_sequence` rolls the second song) a sweep may pick."""
    return frozenset(shift for shift in range(12) if vocal_safe_shift(shift, vocal_free=vocal_free))


SUNG_SAFE = allowed_shifts(False)
"""Transpositions any window may take: 0, 1, 2, 10 and 11."""
QUIET_SAFE = allowed_shifts(True)
"""Transpositions a window known to have no singing may also take: 3 and 9 besides."""


def quiet_bars(song: Any) -> np.ndarray:
    """For each bar of a song's chroma, whether it is known to have no singing: every bar of a song
    whose lyrics say it is instrumental, and the bars no synced lyric line reaches in a song whose
    lines are known (`SongInfo.vocal_seconds`, with `QUIET_TOLERANCE_S` for a line's estimated
    edge). Unknown counts as sung: a song with no synced lyrics has no quiet bars."""
    chroma = getattr(song, "chroma_bars", None)
    count = 0 if chroma is None else len(chroma)
    quiet = np.zeros(count, dtype=bool)
    if not count or not getattr(song, "vocals_known", False):
        return quiet
    times = np.asarray(song.bar_times, dtype=float)
    duration = float(song.duration)
    for bar in range(min(count, len(times))):
        if getattr(song, "instrumental", False):
            quiet[bar] = True
            continue
        end = float(times[bar + 1]) if bar + 1 < len(times) else duration
        quiet[bar] = song.vocal_seconds(float(times[bar]), end) <= QUIET_TOLERANCE_S
    return quiet


def window_quiet(
    quiet: np.ndarray, starts: Sequence[int] | np.ndarray, bars: int = BARS
) -> np.ndarray:
    """For each window start, whether all `bars` bars from it are known to have no singing."""
    values = np.asarray(quiet, dtype=bool)
    return np.array(
        [bool(values[int(start) : int(start) + bars].all()) and int(start) + bars <= len(values)
         for start in starts],
        dtype=bool,
    )


def shift_tier(semitones: int) -> str:
    """Human-interpretable pitch-shift tier for ranking and UI badges."""
    distance = abs(signed_shift(semitones))
    if distance == 0:
        return "natural"
    if distance <= VOCAL_SAFE_SEMITONES:
        return "subtle"
    if distance <= INSTRUMENTAL_SAFE_SEMITONES:
        return "extended"
    return "extreme"


def folded_tempo_gap(bpm_a: float | None, bpm_b: float | None) -> float:
    """Relative BPM gap after folding half/double time (0.5x, 1x, 2x); 0.0 when unknown."""
    if not bpm_a or not bpm_b or bpm_a <= 0 or bpm_b <= 0:
        return 0.0
    ratios = (bpm_b / bpm_a, (bpm_b * 2.0) / bpm_a, (bpm_b * 0.5) / bpm_a)
    return min(abs(ratio - 1.0) for ratio in ratios)


def musical_score(
    cosine: float,
    semitones: int,
    *,
    tempo_gap: float = 0.0,
    phrase_boundary: bool = False,
) -> float:
    """Rank harmonic candidates by musical playability, not raw cosine alone."""
    distance = abs(signed_shift(semitones))
    bonus = 0.03 if phrase_boundary else 0.0
    return float(cosine) - 0.018 * distance - 0.12 * max(0.0, float(tempo_gap)) + bonus


def link_rank(
    payload: Mapping[str, Any],
    similarity: float,
    bpm_a: float | None = None,
    bpm_b: float | None = None,
) -> float:
    """How well a found link plays (`musical_score`): what a sweep keeps per song and the order
    Harmonic matches lists them in."""
    semitones = signed_shift(int(payload.get("transpose") or 0))
    phrase = int(payload.get("a_bar") or 0) % 8 == 0 and int(payload.get("b_bar") or 0) % 8 == 0
    return musical_score(
        similarity, semitones, tempo_gap=folded_tempo_gap(bpm_a, bpm_b), phrase_boundary=phrase
    )


def _bucket_hash(prefix: str, steps: Sequence[tuple[int, int, int]]) -> str:
    encoded = ",".join(f"{d}:{m0}{m1}" for d, m0, m1 in steps).encode("ascii")
    return f"{prefix}:{hashlib.blake2b(encoded, digest_size=6).hexdigest()}"


def extract_buckets(
    chroma: np.ndarray | None,
    starts: Sequence[int] | np.ndarray | None = None,
    *,
    bars: int = BARS,
    max_buckets: int = MAX_BUCKETS_PER_SONG,
) -> tuple[str, ...]:
    """Extract transposition-invariant 7-step chord-delta keys and their 4-step and 3-step
    sub-shingles (`SHORT_STEPS`)."""
    if chroma is None:
        return ()
    values = np.asarray(chroma, dtype=float)
    if values.ndim != 2 or values.shape[1] != 12 or len(values) < bars:
        return ()
    if not np.isfinite(values).all():
        return ()
    chords = read_chords(values)
    # Build per-bar interval delta sequence: ((r[i+1]-r[i])%12, minor[i], minor[i+1])
    steps = [
        ((chords[i + 1][0] - chords[i][0]) % 12, int(chords[i][1]), int(chords[i + 1][1]))
        for i in range(len(chords) - 1)
    ]
    window_starts: Iterable[int]
    if starts is not None:
        window_starts = [int(s) for s in starts if 0 <= int(s) <= len(chords) - bars]
    else:
        window_starts = range(0, len(chords) - bars + 1)

    seen: dict[str, None] = {}
    span = bars - 1
    for start in window_starts:
        window_steps = steps[start : start + span]
        if len(window_steps) < span:
            continue
        # Skip stationary windows with zero root/quality motion
        if all(d == 0 and m0 == m1 for d, m0, m1 in window_steps):
            continue
        full_key = _bucket_hash("d7", window_steps)
        seen.setdefault(full_key, None)
        # shorter runs tolerate a bar or two of quantization noise
        for size, prefix in ((SHINGLE_STEPS, "d4"), (SHORT_STEPS, "d3")):
            for offset in range(0, span - size + 1):
                sub = window_steps[offset : offset + size]
                if any(d != 0 or m0 != m1 for d, m0, m1 in sub):
                    seen.setdefault(_bucket_hash(prefix, sub), None)
        if len(seen) >= max_buckets:
            break
    return tuple(list(seen)[:max_buckets])


@dataclass(frozen=True)
class IndexedSong:
    song_id: int
    artist: str
    bpm: float | None
    beats_per_bar: int
    buckets: tuple[str, ...]


class ChordIndex:
    """In-memory inverted index over compact per-song chord-delta signatures."""

    def __init__(self) -> None:
        self._songs: dict[int, IndexedSong] = {}
        self._postings: dict[str, set[int]] = defaultdict(set)

    def __len__(self) -> int:
        return len(self._songs)

    def add(self, entry: IndexedSong) -> None:
        previous = self._songs.get(entry.song_id)
        if previous is not None:
            for bucket in previous.buckets:
                posting = self._postings.get(bucket)
                if posting is not None:
                    posting.discard(entry.song_id)
                    if not posting:
                        del self._postings[bucket]
        self._songs[entry.song_id] = entry
        for bucket in entry.buckets:
            self._postings[bucket].add(entry.song_id)

    def candidates(
        self,
        song_id: int,
        artist: str,
        bpm: float | None,
        buckets: Sequence[str],
        *,
        allowed_ids: set[int] | None = None,
        max_tempo_gap: float = MAX_TEMPO_GAP,
        max_candidates: int = 250,
    ) -> list[int]:
        """Return candidate partner song IDs colliding in chord-delta buckets and tempo window."""
        if not buckets:
            return []
        hits: Counter[int] = Counter()
        for bucket in buckets:
            posting = self._postings.get(bucket)
            if not posting:
                continue
            weight = BUCKET_WEIGHTS.get(bucket[:2], 1.0)
            for other_id in posting:
                if other_id == song_id:
                    continue
                if allowed_ids is not None and other_id not in allowed_ids:
                    continue
                hits[other_id] += weight
        if not hits:
            return []
        ranked: list[tuple[int, float, int]] = []
        for other_id, overlap in hits.items():
            other = self._songs.get(other_id)
            if other is None:
                continue
            if artist and other.artist and artist == other.artist:
                continue
            gap = folded_tempo_gap(bpm, other.bpm)
            if max_tempo_gap > 0 and bpm and other.bpm and gap > max_tempo_gap:
                continue
            ranked.append((-overlap, gap, other_id))
        ranked.sort()
        return [other_id for _, _, other_id in ranked[:max_candidates]]


def rank_discovery_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    bpm_by_song: Mapping[int, float] | None = None,
    vocal_safe_only: bool = False,
) -> list[dict[str, Any]]:
    """Rank harmonic discovery rows by musical quality (natural keys & tight tempo first). With
    `vocal_safe_only`, a row whose key move `vocal_safe_shift` would not suggest is left out: pass
    only rows not answered yet, so an answered pair always stays listed."""
    bpms = bpm_by_song or {}
    scored: list[tuple[float, int, dict[str, Any]]] = []
    for row in rows:
        item = dict(row)
        payload = item.get("payload")
        if not isinstance(payload, Mapping):
            scored.append((-float(item.get("score") or 0.0), int(item.get("id") or 0), item))
            continue
        semitones = signed_shift(int(payload.get("transpose") or 0))
        vocal_free = payload.get(VOCAL_FREE) is True
        if vocal_safe_only and not vocal_safe_shift(semitones, vocal_free=vocal_free):
            continue
        bpm_a = bpms.get(int(item.get("song_a") or 0))
        bpm_b = bpms.get(int(item.get("song_b") or 0))
        cosine = float(payload.get("similarity") or item.get("score") or 0.0)
        rank = link_rank(payload, cosine, bpm_a, bpm_b)
        enriched = dict(payload)
        enriched["semitones"] = semitones
        enriched["shift_tier"] = shift_tier(semitones)
        enriched["vocal_safe"] = vocal_safe_shift(semitones, vocal_free=vocal_free)
        if bpm_a is not None:
            enriched.setdefault("bpm_a", round(float(bpm_a), 1))
        if bpm_b is not None:
            enriched.setdefault("bpm_b", round(float(bpm_b), 1))
        item["payload"] = enriched
        item["musical_score"] = round(rank, 4)
        scored.append((-rank, int(item.get("id") or 0), item))
    scored.sort(key=lambda entry: (entry[0], entry[1]))
    return [item for _, _, item in scored]


__all__ = [
    "BARS",
    "ChordIndex",
    "INSTRUMENTAL_SAFE_SEMITONES",
    "IndexedSong",
    "MAX_BUCKETS_PER_SONG",
    "MAX_TEMPO_GAP",
    "QUIET_SAFE",
    "SUNG_SAFE",
    "VOCAL_FREE",
    "VOCAL_SAFE_SEMITONES",
    "allowed_shifts",
    "extract_buckets",
    "folded_tempo_gap",
    "link_rank",
    "musical_score",
    "quiet_bars",
    "rank_discovery_rows",
    "shift_tier",
    "signed_shift",
    "vocal_safe_shift",
    "window_quiet",
]
