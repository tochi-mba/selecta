"""Whether two songs belong next to each other, measured before anything is rendered.

The first reel's four tempo-free moves all rated badly, and each had joined songs a DJ wouldn't:
a club track into a ballad's intro at a 32% tempo gap, a folk song into trap. Effects can't rescue
a pairing like that, so these checks come first.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

import numpy as np

from selecta import flags
from selecta.analysis.song import SongInfo

MAX_FOLDED_GAP = 0.16
"""The widest tempo gap a tempo-free move may cross, after folding half and double time."""

MAX_LEVEL_STEP_DB = 4.0
COLD_ENTRY_DB = -3.0
"""A section this far below a song's usual level is an intro or a breakdown, not a landing."""

# The limits below all come from the listener's own ratings (66 seams, re-checked 2026-11-17).
# Every module that gates a move reads them from here, so a limit can't quietly drift apart
# between the planner, the word rules and the fallback path.
CLOSE_TEMPO = 0.045
"""Overlaps within this tempo gap were liked 16 times in 19; beyond it, once in 10."""
FAR_KEYS = 5
"""Songs five or more Camelot steps apart were liked twice in 11, whatever the move."""
STEADY_GRID = 0.8
"""Every rated seam where either beat grid sat between 0.55 and 0.8 was disliked (0 of 6), so
beat-locked moves need this much confidence. Less sure songs still get tempo-free moves."""
MIN_OVERLAP_BARS = 8
"""Every rated 4-bar overlap was disliked (0 of 7); 8 bars or more were liked 16 times in 21."""
ROLL_MAX_GAP = 0.15
ROLL_MAX_KEYS = 3
"""Rolls within 15% tempo and 3 keys were liked 4 times in 5; outside that, 4 in 14."""

# How far `selecta calibrate --apply` may move each gate (`planner.calibrated_gates`), so no fit
# on a handful of ratings can turn a gate off or shut a move out entirely.
CLOSE_TEMPO_RANGE = (0.02, 0.08)
FAR_KEYS_RANGE = (3, 7)
STEADY_GRID_RANGE = (0.6, 0.95)
MIN_OVERLAP_BARS_RANGE = (5, 16)
MAX_FOLDED_GAP_RANGE = (0.08, 0.2)
MAX_LEVEL_STEP_RANGE = (2.5, 6.0)


@dataclass(frozen=True)
class Gates:
    """The limits the move planner (`choose.enumerate_candidates`) applies to a pair. The
    defaults are the hand-set values above; a calibration can move them within their ranges."""

    tempo: float = CLOSE_TEMPO
    keys: int = FAR_KEYS
    grid: float = STEADY_GRID
    overlap: int = MIN_OVERLAP_BARS
    tempo_free_gap: float = MAX_FOLDED_GAP
    level_step: float = MAX_LEVEL_STEP_DB

    @classmethod
    def with_overrides(cls, overrides: Mapping[str, float] | None) -> Gates:
        """Today's gates with `overrides` applied, each held inside its range. Honoured only
        with `planner.calibrated_gates` on; a name or value that doesn't fit is ignored. The
        planner core never reads the file these come from: the Desktop passes them in."""
        if not overrides or not flags.on("planner.calibrated_gates"):
            return DEFAULT_GATES
        moved = {}
        for name, value in overrides.items():
            bounds = GATE_RANGES.get(name)
            if bounds is None or isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            if not np.isfinite(value):
                continue
            held = min(max(float(value), bounds[0]), bounds[1])
            moved[name] = int(round(held)) if name in WHOLE_GATES else held
        return cls(**moved) if moved else DEFAULT_GATES


DEFAULT_GATES = Gates()

_GATES_IN_USE: Callable[[], Gates | None] | None = None


def gates_from(source: Callable[[], Gates | None] | None) -> None:
    """Name where the gates come from when a planner's caller names none (`gates_in_use`). The
    Desktop names its own calibration (`selecta.calibration.desktop_gates`), so the set planner,
    the reels and the seam chooser all apply it; the planner core never reads a file itself.
    None: today's hand-set gates."""
    global _GATES_IN_USE
    _GATES_IN_USE = source


def gates_in_use() -> Gates:
    """The gates a planner applies when its caller names none: what `gates_from` names gives,
    else today's (`DEFAULT_GATES`)."""
    found = _GATES_IN_USE() if _GATES_IN_USE is not None else None
    return found or DEFAULT_GATES
GATE_RANGES: dict[str, tuple[float, float]] = {
    "tempo": CLOSE_TEMPO_RANGE,
    "keys": FAR_KEYS_RANGE,
    "grid": STEADY_GRID_RANGE,
    "overlap": MIN_OVERLAP_BARS_RANGE,
    "tempo_free_gap": MAX_FOLDED_GAP_RANGE,
    "level_step": MAX_LEVEL_STEP_RANGE,
}
WHOLE_GATES = frozenset({"keys", "overlap"})

_TIMBRE_COEFFICIENTS = slice(1, 14)
_TIMBRE_WIDTH = _TIMBRE_COEFFICIENTS.stop


def folded_gap(a: SongInfo, b: SongInfo) -> float:
    """The tempo gap as it feels, since trackers and producers both double and halve."""
    return min(abs(a.bpm * ratio / b.bpm - 1.0) for ratio in (0.5, 1.0, 2.0))


_HALF_TIME_ABOVE_BPM = 135.0


def pulse(song: SongInfo) -> float:
    """The beat a person would nod to, since fast grids are usually half-time songs."""
    return song.period * (2.0 if song.bpm > _HALF_TIME_ABOVE_BPM else 1.0)


def felt_bpm(song: SongInfo) -> float:
    return 60.0 / pulse(song)


def fold_ratio(a: SongInfo, b: SongInfo) -> float:
    """How many of B's beats pass for each of A's: 2 against a double-time B, 0.5 against a
    half-time one, 1 otherwise. An 87 BPM song and a 174 BPM one share a single pulse, which is
    how a DJ crosses from hip-hop to drum and bass without touching the pitch."""
    return min((1.0, 2.0, 0.5), key=lambda ratio: abs(a.bpm * ratio / b.bpm - 1.0))


def ishizaki_tempo_comfort(a: SongInfo, b: SongInfo) -> float:
    """Perceptual tempo-change comfort in [0, 1] after Ishizaki et al. (2009): listeners tolerate
    speeding a track up substantially better than slowing it down (~1.227x vs ~0.852x), and 86%
    of professional blends stay within 5%."""
    fold = fold_ratio(a, b)
    folded_b = b.bpm / fold
    if folded_b <= 0 or a.bpm <= 0:
        return 0.0
    # Upward tempo progression (folded_b > a.bpm) feels markedly more natural than dragging down
    ratio = folded_b / a.bpm
    delta = ratio - 1.0
    if abs(delta) <= 0.015:
        return 1.0
    # Slowing down (folded_b < a.bpm, delta < 0) incurs ~1.5x higher discomfort per percent
    penalty_scale = 0.085 if delta < 0 else 0.125
    return float(np.clip(1.0 - abs(delta) / penalty_scale, 0.0, 1.0))


def timbre_window_similarity(
    a: SongInfo, b: SongInfo, exit_bar: int, entry_bar: int, bars: int
) -> float:
    """Local MFCC timbre similarity [0, 1] over the actual transition bars (Vande Veire 2018 /
    Mosaikbox 2024: sonic continuity ranks ahead of key matching for smooth transitions)."""
    if a.mfcc_bars is None or b.mfcc_bars is None:
        return 0.75
    if a.mfcc_bars.ndim != 2 or b.mfcc_bars.ndim != 2:
        return 0.75
    width = min(a.mfcc_bars.shape[1], b.mfcc_bars.shape[1], _TIMBRE_WIDTH)
    if width <= 2:
        return 0.75
    span = max(bars, 4)
    va = a.mfcc_bars[max(exit_bar - span, 0) : max(exit_bar, 1), 1:width]
    vb = b.mfcc_bars[max(entry_bar, 0) : max(entry_bar + span, 1), 1:width]
    if va.size == 0 or vb.size == 0:
        return 0.75
    ma, mb = va.mean(axis=0).astype(np.float64), vb.mean(axis=0).astype(np.float64)
    na, nb = float(np.linalg.norm(ma)), float(np.linalg.norm(mb))
    if na < 1e-6 or nb < 1e-6:
        return 0.75
    cos = float(np.dot(ma, mb) / (na * nb))
    return float(np.clip(0.5 + 0.5 * cos, 0.0, 1.0))


def relative_level(song: SongInfo, first_bar: int, last_bar: int) -> float | None:
    """How loud these bars are against the song's own usual level, in dB."""
    if song.rms_db_bars is None or song.rms_db_bars.size == 0:
        return None
    block = song.rms_db_bars[max(first_bar, 0) : max(last_bar, 0)]
    return float(block.mean() - np.median(song.rms_db_bars)) if block.size else None


def level_step(a: SongInfo, b: SongInfo, exit_bar: int, entry_bar: int) -> float | None:
    """How much louder B's first bars are than A's last, after each song's loudness match."""
    if a.rms_db_bars is None or b.rms_db_bars is None:
        return None
    before = a.rms_db_bars[max(exit_bar - 4, 0) : exit_bar]
    after = b.rms_db_bars[entry_bar : entry_bar + 4]
    if before.size == 0 or after.size == 0:
        return None
    return float((after.mean() + b.gain_db) - (before.mean() + a.gain_db))


def _timbre(song: SongInfo) -> np.ndarray | None:
    bars = song.mfcc_bars
    # too few coefficients (an older or partial analysis) would give a shorter vector than the
    # rest of the library, and np.stack refuses mixed widths, so such a song has no timbre
    if bars is None or bars.ndim != 2 or bars.shape[0] == 0 or bars.shape[1] < _TIMBRE_WIDTH:
        return None
    return bars[:, _TIMBRE_COEFFICIENTS].mean(axis=0)


@dataclass
class TimbreSpace:
    """Distances scaled so 1.0 means a typical pair from this library."""

    mean: np.ndarray
    scale: np.ndarray
    typical: float

    @classmethod
    def fit(cls, songs: Iterable[SongInfo]) -> TimbreSpace | None:
        found = [vector for vector in map(_timbre, songs) if vector is not None]
        if len(found) < 4:
            return None
        vectors = np.stack(found)
        mean, scale = vectors.mean(axis=0), vectors.std(axis=0) + 1e-6
        scaled = (vectors - mean) / scale
        distances = np.sqrt(((scaled[:, None] - scaled[None]) ** 2).sum(-1))
        typical = float(np.median(distances[np.triu_indices(len(found), 1)]))
        return cls(mean, scale, typical or 1.0)

    def distance(self, a: SongInfo, b: SongInfo) -> float | None:
        va, vb = _timbre(a), _timbre(b)
        if va is None or vb is None:
            return None
        return float(np.sqrt((((va - vb) / self.scale) ** 2).sum()) / self.typical)

    def _scaled(self, song: SongInfo) -> np.ndarray | None:
        vector = _timbre(song)
        return None if vector is None else (vector - self.mean) / self.scale

    def trajectory_fit(
        self, previous: SongInfo | None, current: SongInfo, song: SongInfo
    ) -> float | None:
        """How close `song` sits to where the set is heading, 0 to 1 (planner.style_trajectory). The
        target keeps moving the way the set has been moving, pulled back toward the library's
        centre:
        0.4 x centre + 0.6 x (1.1 x current - 0.1 x previous) (Vande Veire and De Bie 2018, whose
        style-guided mix was preferred by 17 of 18 listeners). The centre is 0 in this scaled
        space."""
        here, there = self._scaled(current), self._scaled(song)
        if here is None or there is None:
            return None
        before = self._scaled(previous) if previous is not None else None
        heading = here if before is None else 1.1 * here - 0.1 * before
        target = 0.6 * heading
        return max(0.0, 1.0 - float(np.sqrt(((there - target) ** 2).sum())) / self.typical)
