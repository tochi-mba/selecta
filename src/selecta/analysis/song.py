"""Everything known about one song, gathered for planning and rendering.

Cues are generated here rather than found. DJs agree on an exact cue only about a quarter of the
time, so a song has several valid ones, and the planner scores them jointly with the transition.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from selecta import flags
from selecta.config import Settings
from selecta.lyrics.lrclib import Line, parse_lrc


def load_features(*args, **kwargs):
    """`analysis.pipeline.load_features`, imported when first called. The pipeline loads the
    beat tracker with torch, librosa and scipy, about 300 MB that the Cloud API never uses:
    it only reads songs. Importing it here at module load put the staging API at 354 MB of its
    512 MB before a request, and uploads ran it out of memory (2026-11-30)."""
    from selecta.analysis.pipeline import load_features as load

    return load(*args, **kwargs)


TARGET_LUFS = -14.0
PEAK_CEILING_DB = -1.0
GAIN_RANGE_DB = (-60.0, 24.0)
"""The levels a song may play at (`level_db`): what an export accepts
(`workers.export_join.check_timeline`, `hosted_render.GAIN_RANGE_DB`). A near-silent file would
otherwise ask for over 100 dB of gain (C16)."""
CLIP_CEILING_DB = -1.1
"""The true peak a rendered clip is held to where its songs mix (`render.dsp.limit`)."""
VOCAL_MARGIN = 0.25
HOOK_LEAD_BARS = (4, 8, 16)
# analysis.drops: a drop is a section that comes in this much louder than the bars before it (the
# step `arrival_at` already counts as an arrival), with the low band's share of the level up by
# this much: the kick and bass are back ("Smooth DJ mix transitions": the drop is the payoff).
DROP_ENERGY_RISE = 0.12
DROP_LOW_RISE = 0.04
DROP_LOOK_BARS = 4
# r8d: what a SongInfo is built from. The raw beats and the waveform stay in the file unread.
SONG_ARRAYS = (
    "beats",
    "bar_starts",
    "energy_bars",
    "low_share_bars",
    "chroma_bars",
    "rms_db_bars",
    "mfcc_bars",
)
RHYTHM_ARRAYS = ("pattern_bars", "swing_bars")
"""Each bar's drum pattern and swing (`features.rhythm_bars`). Songs analysed before these
existed don't have them until they are measured again in spare time (`analysis.refresh`): an
absent pattern is no opinion on rhythm. Read only with `planner.rhythm_fit` on, so with it off
nothing more is read."""

EXTRA_BAR_ARRAYS = (
    "vocal_bars",
    "keyness_bars",
    "centroid_bars",
    "sub_bass_bars",
    "tone_low_bars",
    "tone_high_bars",
)
"""Optional per-bar vocal activity, tonal clarity, brightness, sub-bass share and tone (bass and
treble against the middle, in dB: `features.tone_bars`) arrays. A song analysed before one of
them existed lacks it, which its reader takes as no opinion, until it is measured again in spare
time (`analysis.refresh`)."""

EXTRA_BAR_FLAGS = ("planner.smart_routing", "planner.move_shaping", "render.tone_match")
"""The flags that read `EXTRA_BAR_ARRAYS`; with all of them off, none is read."""

CORRECTED_BAR_ARRAYS = (*SONG_ARRAYS[2:], *EXTRA_BAR_ARRAYS)
"""Every per-bar array a tempo correction to half or double moves with the bars
(`_at_corrected_tempo`). The drum pattern and swing (`RHYTHM_ARRAYS`) are dropped instead."""

TONE_QUIET_DB = 30.0
"""A bar this far below the song's loudest bar (`rms_db_bars`) is too quiet to say its tone."""


def song_arrays() -> tuple[str, ...]:
    """The arrays a `SongInfo` is built from in this build."""
    arrays = SONG_ARRAYS
    if flags.on("planner.rhythm_fit"):
        arrays = arrays + RHYTHM_ARRAYS
    if any(flags.on(name) for name in EXTRA_BAR_FLAGS):
        arrays = arrays + EXTRA_BAR_ARRAYS
    return arrays

Family = Literal["hiphop", "rnb", "dance", "afro", "latin", "rock", "pop", "other"]

_FAMILIES: tuple[tuple[str, str], ...] = (
    ("afro", r"afro|amapiano|highlife|fuji"),
    ("hiphop", r"rap|hip.?hop|trap|drill|grime"),
    ("latin", r"latin|reggaeton|salsa|bachata|cumbia|dembow|regional mexican|corrido"),
    ("rnb", r"r&b|rnb|soul|funk"),
    ("dance", r"dance|house|techno|trance|electro|edm|garage|disco|drum|bass|club"),
    ("rock", r"rock|metal|punk|indie|alternativ|grunge|new wave"),
    ("pop", r"pop|singer|k-pop"),
)


def genre_family(genre: str | None) -> Family:
    text = (genre or "").lower()
    for family, pattern in _FAMILIES:
        if re.search(pattern, text):
            return family  # type: ignore[return-value]
    return "other"


def level_db(lufs: float, peak_db: float) -> float:
    """The level a song plays at in a mix: up or down to `TARGET_LUFS`, never lifting its loudest
    sample over `PEAK_CEILING_DB`, held inside `GAIN_RANGE_DB` (C16). 0 for a song whose loudness
    or peak isn't a finite number: silence measures minus infinity, and such a song is left where
    it is, not lifted 24 dB on the strength of its peak alone. A device plays songs by the same
    rule (web/src/engine/level.ts `gainDb`; T-20261204-c3e4). `hosted_render.gain_db` is this,
    rounded."""
    if not (math.isfinite(lufs) and math.isfinite(peak_db)):
        return 0.0
    wanted = min(TARGET_LUFS - lufs, PEAK_CEILING_DB - peak_db)
    low, high = GAIN_RANGE_DB
    return float(min(high, max(low, wanted)))


@dataclass(frozen=True)
class Cue:
    bar: int
    time: float
    kind: str
    quality: float
    vocal_free_bars: int


@dataclass
class SongInfo:
    id: int
    path: str
    artist: str
    title: str
    genre: str | None
    family: Family
    duration: float
    bpm: float
    beats: np.ndarray
    bar_starts: np.ndarray
    beats_per_bar: int
    constant_tempo: bool
    grid_confidence: float
    sections: list[dict]
    camelot: str
    key_confidence: float
    lufs: float
    peak_db: float
    energy: float
    energy_bars: np.ndarray
    low_share_bars: np.ndarray
    lines: list[Line] = field(default_factory=list)
    vocals_known: bool = False
    instrumental: bool = False
    chroma_bars: np.ndarray | None = None
    rms_db_bars: np.ndarray | None = None
    mfcc_bars: np.ndarray | None = None
    pattern_bars: np.ndarray | None = None
    swing_bars: np.ndarray | None = None
    vocal_bars: np.ndarray | None = None
    keyness_bars: np.ndarray | None = None
    centroid_bars: np.ndarray | None = None
    sub_bass_bars: np.ndarray | None = None
    tone_low_bars: np.ndarray | None = None
    tone_high_bars: np.ndarray | None = None
    _line_index: tuple | None = field(default=None, repr=False, compare=False)
    _phrases: dict[int, float] | None = field(default=None, repr=False, compare=False)
    _drops: list[int] | None = field(default=None, repr=False, compare=False)

    @property
    def name(self) -> str:
        return f"{self.artist} - {self.title}"

    @property
    def bar_times(self) -> np.ndarray:
        return self.beats[self.bar_starts]

    @property
    def gain_db(self) -> float:
        """Loudness match, held back so a quiet song isn't pushed into clipping (`level_db`)."""
        return level_db(self.lufs, self.peak_db)

    @property
    def headroom_db(self) -> float:
        """How far the song's loudest sample sits under the clip limiter's ceiling once it plays
        at `gain_db`: `CLIP_CEILING_DB - (peak_db + gain_db)`. A song held back by its own peak
        has none (-0.1 dB); a loud master turned down to the target has the most."""
        return float(CLIP_CEILING_DB - (self.peak_db + self.gain_db))

    @property
    def period(self) -> float:
        return 60.0 / self.bpm

    def bar_time(self, bar: int) -> float:
        bars = self.bar_times
        return float(bars[int(np.clip(bar, 0, bars.size - 1))])

    def bar_at(self, time: float) -> int:
        return int(
            np.clip(np.searchsorted(self.bar_times, time + 1e-3) - 1, 0, self.bar_times.size - 1)
        )

    def beat_index_of_bar(self, bar: int) -> int:
        return int(self.bar_starts[int(np.clip(bar, 0, self.bar_starts.size - 1))])


    def mid_line(self, time: float, margin: float = 0.15) -> bool:
        """Whether a line is under way here. A boundary between two lines is a fine place to cut,
        which matters for rap, where lines often leave no gap at all."""
        return any(line.start + margin < time < line.end - margin for line in self.lines)

    def vocal_seconds(self, start: float, end: float) -> float:
        """How much singing falls in this stretch. Planning asks this constantly, so it only looks
        at lines near the stretch, which LRC's in-order lines make possible."""
        lines = self.lines
        if not lines or end <= start:
            return 0.0
        if self._line_index is None or self._line_index[0] is not lines:
            self._line_index = (lines, [line.start for line in lines])
        first = max(bisect_right(self._line_index[1], start) - 1, 0)
        total = 0.0
        for line in lines[first:]:
            if line.start >= end:
                break
            if line.end > start:
                total += min(end, line.end) - max(start, line.start)
        return total

    def vocal_free_after(self, time: float) -> float:
        """Seconds of no singing from here, or the rest of the song if there's no more."""
        if not self.vocals_known:
            return 0.0
        following = [line.start for line in self.lines if line.end > time]
        return (min(following) - time) if following else (self.duration - time)

    def vocal_free_before(self, time: float) -> float:
        if not self.vocals_known:
            return 0.0
        earlier = [line.end for line in self.lines if line.start < time]
        return (time - max(earlier)) if earlier else time

    def has_vocal_signal(self) -> bool:
        """True when vocals are known via synced lyrics, instrumental flag, or bar vocal_bars."""
        return bool(
            self.vocals_known
            or self.instrumental
            or (self.vocal_bars is not None and self.vocal_bars.size > 0)
        )

    def vocal_activity_at(self, bar: int) -> float | None:
        """Estimated vocal presence [0, 1] for `bar`, from lyrics if known else `vocal_bars`."""
        if self.instrumental:
            return 0.0
        if self.vocals_known:
            start = self.bar_time(bar)
            end = (
                self.bar_time(bar + 1)
                if bar + 1 < self.bar_starts.size
                else start + self.period * self.beats_per_bar
            )
            span = max(end - start, 1e-6)
            return float(np.clip(self.vocal_seconds(start, end) / span, 0.0, 1.0))
        if self.vocal_bars is not None and 0 <= bar < self.vocal_bars.size:
            return float(self.vocal_bars[bar])
        return None

    def bar_vocal_free(self, bar: int, threshold: float = 0.32) -> bool | None:
        """Whether `bar` is free of singing, or None when no vocal signal exists."""
        level = self.vocal_activity_at(bar)
        return None if level is None else level < threshold

    def estimated_vocal_seconds(self, start: float, end: float) -> float:
        """Seconds of singing in `[start, end]`, using exact lyrics when known else `vocal_bars`."""
        if self.instrumental or end <= start:
            return 0.0
        if self.vocals_known:
            return self.vocal_seconds(start, end)
        if self.vocal_bars is None or self.vocal_bars.size == 0:
            return 0.0
        first_bar = self.bar_at(start)
        last_bar = min(self.bar_at(end), self.vocal_bars.size - 1)
        bar_len = self.period * self.beats_per_bar
        total = 0.0
        for bar in range(first_bar, last_bar + 1):
            b0 = self.bar_time(bar)
            b1 = self.bar_time(bar + 1) if bar + 1 < self.bar_starts.size else b0 + bar_len
            overlap = max(0.0, min(end, b1) - max(start, b0))
            if overlap > 0 and float(self.vocal_bars[bar]) >= 0.35:
                total += overlap * float(np.clip(self.vocal_bars[bar], 0.0, 1.0))
        return total

    def keyness_mean(self, start_bar: int, end_bar: int) -> float:
        """Mean tonal clarity [0, 1] across `[start_bar, end_bar)`. Computed from stored
        `keyness_bars` or on the fly from `chroma_bars`, defaulting to 0.55."""
        lo = max(0, start_bar)
        hi = max(lo + 1, end_bar)
        if self.keyness_bars is not None and self.keyness_bars.size:
            sl = self.keyness_bars[lo : min(hi, self.keyness_bars.size)]
            if sl.size:
                return float(np.mean(sl))
        if self.chroma_bars is not None and self.chroma_bars.size:
            from selecta.analysis.key import keyness_from_chroma

            sl = self.chroma_bars[lo : min(hi, self.chroma_bars.shape[0])]
            if sl.size:
                return float(np.mean(keyness_from_chroma(sl)))
        return 0.55

    def sub_bass_mean(self, start_bar: int, end_bar: int) -> float:
        """Mean sub-bass share (<90 Hz vs <200 Hz) in [0, 1], defaulting to 0.45."""
        if self.sub_bass_bars is None or self.sub_bass_bars.size == 0:
            return 0.45
        lo = max(0, start_bar)
        hi = min(max(lo + 1, end_bar), self.sub_bass_bars.size)
        return float(np.mean(self.sub_bass_bars[lo:hi])) if hi > lo else 0.45

    def centroid_mean(self, start_bar: int, end_bar: int) -> float:
        """Mean spectral centroid in Hz across `[start_bar, end_bar)`, defaulting to 1800 Hz."""
        if self.centroid_bars is None or self.centroid_bars.size == 0:
            return 1800.0
        lo = max(0, start_bar)
        hi = min(max(lo + 1, end_bar), self.centroid_bars.size)
        return float(np.mean(self.centroid_bars[lo:hi])) if hi > lo else 1800.0

    def tone(self, start_bar: int, end_bar: int) -> tuple[float, float] | None:
        """The song's bass and treble against its middle in dB (`tone_low_bars`,
        `tone_high_bars`) across `[start_bar, end_bar)`: the median of the bars loud enough to
        say (within `TONE_QUIET_DB` of the song's loudest bar). None when the song has no tone
        facts or fewer than two such bars there: no opinion."""
        low, high = self.tone_low_bars, self.tone_high_bars
        if low is None or high is None or low.size == 0 or low.shape != high.shape:
            return None
        lo = max(0, int(start_bar))
        hi = min(int(end_bar), low.size)
        if hi - lo < 2:
            return None
        keep = np.ones(hi - lo, dtype=bool)
        level = self.rms_db_bars
        if level is not None and level.shape == low.shape:
            keep = level[lo:hi] >= float(np.max(level)) - TONE_QUIET_DB
        if int(np.count_nonzero(keep)) < 2:
            return None
        return float(np.median(low[lo:hi][keep])), float(np.median(high[lo:hi][keep]))

    def breakdown_spans(self) -> list[tuple[int, int]]:
        """Contiguous low-energy/low-bass breakdown spans (>= 4 bars) useful for breakdown swaps."""
        if self.energy_bars is None or self.energy_bars.size < 8:
            return []
        usual_e = float(np.median(self.energy_bars))
        usual_low = float(np.median(self.low_share_bars)) if self.low_share_bars.size else 0.3
        low_mask = (self.energy_bars < usual_e * 0.78) & (
            self.low_share_bars < max(usual_low * 0.8, 0.25)
        )
        spans: list[tuple[int, int]] = []
        start = None
        for idx, flag in enumerate(low_mask):
            if flag and start is None:
                start = idx
            elif not flag and start is not None:
                if idx - start >= 4:
                    spans.append((start, idx))
                start = None
        if start is not None and low_mask.size - start >= 4:
            spans.append((start, int(low_mask.size)))
        return spans

    def bars_in(self, seconds: float) -> int:
        bar_length = self.period * self.beats_per_bar
        return int(max(seconds, 0.0) / bar_length)

    def phrase_starts(self) -> dict[int, float]:
        """Bars where a musical phrase begins, and how sure each one is. Listeners count in
        phrases of eight bars from wherever a section starts, so a transition that lands between
        phrase lines feels bumpy however clean the beatmatch. Section starts are the surest lines
        (1.0), every eighth bar inside a section is next (0.6), and a four-bar leftover at the end
        of an odd-length section gets a weak line (0.3) so long sections still offer a late exit."""
        if self._phrases is None:
            found: dict[int, float] = {}
            for section in self.sections:
                start, end = section["start_bar"], section["end_bar"]
                found[start] = 1.0
                for bar in range(start + 8, end, 8):
                    found[bar] = max(found.get(bar, 0.0), 0.6)
                if (end - start) % 8 == 4 and end - 4 > start:
                    found[end - 4] = max(found.get(end - 4, 0.0), 0.3)
            self._phrases = found
        return self._phrases

    def drop_start_bars(self) -> list[int]:
        """Bars where a drop lands: a section that comes in loud after quieter bars, with its kick
        and bass back. Read from the bar arrays every analysed song already has, in both Cloud
        modes, so nothing is measured again (analysis.drops)."""
        if self._drops is None:
            energy, low = self.energy_bars, self.low_share_bars
            found: list[int] = []
            if energy is not None and energy.size and low is not None and low.size == energy.size:
                for section in self.sections[1:]:
                    start = int(section["start_bar"])
                    if start < DROP_LOOK_BARS or start + 1 >= energy.size:
                        continue
                    before = slice(start - DROP_LOOK_BARS, start)
                    stop = min(start + DROP_LOOK_BARS, int(section["end_bar"]), energy.size)
                    after = slice(start, stop)
                    rise = float(energy[after].mean()) - float(energy[before].mean())
                    low_rise = float(low[after].mean()) - float(low[before].mean())
                    if rise >= DROP_ENERGY_RISE and low_rise >= DROP_LOW_RISE:
                        found.append(start)
            self._drops = found
        return self._drops

    def section_at(self, bar: int) -> dict | None:
        for section in self.sections:
            if section["start_bar"] <= bar < section["end_bar"]:
                return section
        return None

    def section_label_at(self, bar: int) -> str | None:
        for section in self.sections:
            if section["start_bar"] <= bar < section["end_bar"]:
                return section["label"]
        return None

    def arrival_at(self, time: float, slack_bars: int = 1) -> bool:
        """Whether this moment lands on something: a chorus coming in, or the energy stepping
        up. A roll or build promises an arrival, and the next song has to deliver one."""
        bar = self.bar_at(time)
        if any(abs(bar - start) <= slack_bars for start in self.chorus_start_bars()):
            return True
        energy = self.energy_bars
        if energy is None or energy.size == 0 or bar >= energy.size:
            return False
        before = float(energy[max(bar - 4, 0) : bar].mean()) if bar > 0 else 0.0
        after = float(energy[bar : min(bar + 2, energy.size)].mean())
        return after - before >= 0.12

    def chorus_end_bars(self) -> list[int]:
        return [s["end_bar"] for s in self.sections if s["label"] == "chorus"]

    def chorus_start_bars(self) -> list[int]:
        return [s["start_bar"] for s in self.sections if s["label"] == "chorus"]

    def exit_cues(self, min_played: float = 60.0, party: bool = True) -> list[Cue]:
        """Where A could finish. A's vocal must be finished by then, never cut mid-line.

        Normally a chorus has to have played first. If that leaves nowhere to go, because a
        chorus was only found at the very end, the time floor alone applies.
        """
        first_chorus_end = min(self.chorus_end_bars(), default=None)
        floor = min_played
        if first_chorus_end is not None:
            floor = max(self.bar_time(first_chorus_end), min_played)
        if flags.on("analysis.drops"):
            # the payoff first: a song with a drop is left only once its first drop has played
            first_drop = min(self.drop_start_bars(), default=None)
            section = self.section_at(first_drop) if first_drop is not None else None
            if section is not None:
                floor = max(floor, self.bar_time(int(section["end_bar"])))
        phrases = flags.on("analysis.phrases")
        cues = self._exit_cues_after(floor, party, phrases)
        cues = cues or self._exit_cues_after(min_played, party, phrases)
        # a short song may have no phrase line left after the floor; leaving mid-phrase still
        # beats having no way out at all
        return cues or (self._exit_cues_after(min_played, party, False) if phrases else cues)

    def _exit_cues_after(self, floor: float, party: bool, phrases: bool = False) -> list[Cue]:
        bars = self.bar_times
        choruses = set(self.chorus_end_bars())
        cues: list[Cue] = []
        seen: set[int] = set()

        candidates: list[tuple[int, dict, float | None]] = [
            (s["end_bar"], s, None) for s in self.sections
        ]
        if phrases:
            # only phrase lines offer an exit: an 8-bar line inside a section, or the weak 4-bar
            # leftover at the end of an odd-length one, never any mid-phrase bar
            phrases = self.phrase_starts()
            for section in self.sections:
                for bar in range(section["start_bar"] + 4, section["end_bar"], 4):
                    strength = phrases.get(bar, 0.0)
                    if strength >= 0.6:
                        candidates.append((bar, section, 0.55))
                    elif strength > 0.0:
                        candidates.append((bar, section, 0.4))
        else:
            for section in self.sections:
                candidates += [
                    (bar, section, None)
                    for bar in range(section["start_bar"] + 4, section["end_bar"], 4)
                ]
        for bar, section, base in candidates:
            if bar in seen or bar >= bars.size or bar < 4:
                continue
            seen.add(bar)
            time = float(bars[bar])
            if time < floor or self.duration - time < 2.0:
                continue
            if self.vocals_known and self.mid_line(time):
                continue
            is_section_end = bar == section["end_bar"]
            quality = base if base is not None else 0.45
            kind = "phrase"
            if bar in choruses:
                quality, kind = 0.9, "after chorus"
            elif is_section_end:
                quality, kind = 0.65, "after section"
            if section["label"] == "outro":
                quality, kind = max(quality, 0.7), "outro"
            if party:
                quality *= _play_time_fit(time)
            if not self.vocals_known:
                quality *= 0.8
            cues.append(
                Cue(bar, time, kind, round(quality, 3), self.bars_in(self.vocal_free_after(time)))
            )
        return sorted(cues, key=lambda c: -c.quality)

    def entry_cues(self, min_remaining: float = 60.0) -> list[Cue]:
        """Where B could start: phrase starts in the first part of the song."""
        bars = self.bar_times
        limit = self.duration * 0.55
        cues: list[Cue] = []
        seen: set[int] = set()
        drops = set(self.drop_start_bars()) if flags.on("analysis.drops") else set()
        for section in self.sections:
            bar = section["start_bar"]
            if bar in seen or bar >= bars.size:
                continue
            seen.add(bar)
            time = float(bars[bar])
            if time > limit or self.duration - time < min_remaining:
                continue
            free = self.vocal_free_after(time)
            if self.vocals_known and self.mid_line(time):
                continue
            if bar == 0:
                quality, kind = 0.85, "song start"
            elif drops and bar in drops:
                quality, kind = 0.7, "drop"
            elif section["label"] == "chorus":
                quality, kind = 0.7, "chorus"
            elif section["label"] == "verse":
                quality, kind = 0.6, "verse"
            else:
                quality, kind = 0.5, section["label"]
            cues.append(Cue(bar, time, kind, quality, self.bars_in(free)))
        for chorus in self.chorus_start_bars():
            for lead_bars in HOOK_LEAD_BARS:
                bar = chorus - lead_bars
                if bar < 0 or bar in seen or bar >= bars.size:
                    continue
                time = float(bars[bar])
                if time > limit or self.duration - time < min_remaining:
                    continue
                if self.vocals_known and self.mid_line(time):
                    continue
                seen.add(bar)
                free = self.vocal_free_after(time)
                cues.append(Cue(bar, time, "before chorus", 0.75, self.bars_in(free)))
        return sorted(cues, key=lambda c: -c.quality)


def _play_time_fit(time: float, low: float = 105.0, high: float = 180.0) -> float:
    """Party mode wants a song to play for about 1:45 to 3:00."""
    if time < low:
        return 0.55 + 0.45 * time / low
    if time <= high:
        return 1.0
    return max(0.6, 1.0 - (time - high) / 200.0)


def refine_sections(sections: list[dict], lines: list[Line], bar_times: np.ndarray) -> list[dict]:
    """Lines that repeat across a song are strong evidence of a chorus, so blend them in."""
    if not lines:
        return sections
    repeats = Counter(" ".join(line.words) for line in lines if len(line.words) >= 2)
    refined = []
    for section in sections:
        start = bar_times[section["start_bar"]]
        end_bar = min(section["end_bar"], bar_times.size - 1)
        end = bar_times[end_bar]
        inside = [line for line in lines if start <= line.start < end]
        updated = dict(section)
        if inside:
            repeated = [line for line in inside if repeats.get(" ".join(line.words), 0) >= 2]
            share = len(repeated) / len(inside)
            updated["chorus_prob"] = round(float(0.5 * section["chorus_prob"] + 0.6 * share), 3)
            if updated["label"] in {"verse", "chorus", "break"}:
                updated["label"] = "chorus" if updated["chorus_prob"] >= 0.55 else "verse"
        elif section["label"] in {"verse", "chorus"}:
            updated["label"] = "instrumental"
            updated["chorus_prob"] = round(section["chorus_prob"] * 0.4, 3)
        refined.append(updated)
    return refined


def _at_corrected_tempo(features: dict, sections: list[dict], found: float, right: float):
    """When analysis heard a song at half or double its real speed, the beats and bars have to
    change with it, or it would be mixed as if it were still at the wrong speed. Every per-bar
    array changes with the bars (`CORRECTED_BAR_ARRAYS`), so none is left a different length from
    the song's bars and dropped as unreadable. A correction that isn't half or double only changes
    what the tempo is called, since there's no way to know where those beats would fall."""
    ratio = right / found if found else 1.0
    if abs(ratio - 2.0) < 0.1 or abs(ratio - 0.5) < 0.05:
        # a bar's 16 steps don't survive halving or doubling the bar, so the corrected song's
        # rhythm is unknown rather than wrong; an optional array that never fitted the song's
        # bars was never read (`_extra_bars`) and isn't made to fit now
        bars = features["bar_starts"].size
        features = {
            k: v
            for k, v in features.items()
            if k not in RHYTHM_ARRAYS
            and (k not in EXTRA_BAR_ARRAYS or getattr(v, "shape", None) == (bars,))
        }
    beats = features["beats"]
    bar_arrays = CORRECTED_BAR_ARRAYS
    if abs(ratio - 2.0) < 0.1:
        doubled = np.empty(beats.size * 2 - 1, dtype=beats.dtype)
        doubled[::2] = beats
        doubled[1::2] = (beats[:-1] + beats[1:]) / 2
        changed = {**features, "beats": doubled, "bar_starts": features["bar_starts"] * 2}
        starts = changed["bar_starts"]
        whole = np.arange(
            starts[0], doubled.size, (starts[1] - starts[0]) // 2 if starts.size > 1 else 4
        )
        changed["bar_starts"] = whole
        factor = whole.size / max(starts.size, 1)
        for name in bar_arrays:
            if name in features:
                changed[name] = np.repeat(features[name], 2, axis=0)[: whole.size]
        return changed, [_scaled_section(section, factor) for section in sections]
    if abs(ratio - 0.5) < 0.05:
        starts = features["bar_starts"]
        halved = beats[::2]
        whole = (starts[::2] // 2).astype(starts.dtype)
        changed = {**features, "beats": halved, "bar_starts": whole}
        for name in bar_arrays:
            if name in features:
                changed[name] = features[name][::2][: whole.size]
        return changed, [_scaled_section(section, 0.5) for section in sections]
    return features, sections


def _scaled_section(section: dict, factor: float) -> dict:
    return {
        **section,
        "start_bar": int(section["start_bar"] * factor),
        "end_bar": int(section["end_bar"] * factor),
    }


def load_song(conn: sqlite3.Connection, settings: Settings, song_id: int) -> SongInfo:
    # a store connection the library slice handed down (engine_store.library_rows) reads too
    through = getattr(conn, "store", None)
    if flags.on("core.engine_store") and (through is not None or not conn.in_transaction):
        # The store reads the last commit through its own connection. A caller with writes
        # still pending on `conn` reads through `conn` below instead, so it sees them as before.
        from selecta.engine_store import library
        from selecta.engine_store import songs as stored

        return stored.load_song(
            through or library.store_of(conn),
            library.artifacts_for(settings),
            song_id,
            legacy=settings.features_dir,
        )
    row = conn.execute(
        "SELECT s.*, a.bpm, a.constant_tempo, a.grid_confidence, a.beats_per_bar, a.camelot, "
        "a.key_confidence, a.lufs, a.peak_db, a.energy, a.sections "
        "FROM songs s JOIN analysis a ON a.song_id = s.id WHERE s.id = ?",
        (song_id,),
    ).fetchone()
    if row is None:
        raise KeyError(f"song {song_id} hasn't been analysed")
    if flags.on("core.engine_store"):
        # reached with writes pending on `conn`: read this file, not the store, as the rows are
        features = dict(load_features(settings, song_id, song_arrays(), from_file=True))
    else:
        features = dict(load_features(settings, song_id, song_arrays()))
    lyric = conn.execute("SELECT * FROM lyrics WHERE song_id = ?", (song_id,)).fetchone()
    corrected = conn.execute(
        "SELECT bpm, camelot FROM song_overrides WHERE song_id = ?", (song_id,)
    ).fetchone()
    return build_song(row, features, lyric, corrected)


def build_song(row, features: dict, lyric, corrected) -> SongInfo:
    """A `SongInfo` from a song's facts (`row`: its identity joined with its analysis), its
    arrays, its lyrics row and its correction, either of which may be None. Shared by the
    library's own read above and the engine store's (`engine_store.songs`)."""
    lines: list[Line] = []
    vocals_known = False
    instrumental = False
    if lyric is not None:
        if lyric["status"] == "synced":
            lines = parse_lrc(lyric["synced"], row["duration"])
            vocals_known = bool(lines)
        elif lyric["status"] == "instrumental":
            vocals_known = True
            instrumental = True

    raw_sections = json.loads(row["sections"])
    bpm = row["bpm"]
    camelot = row["camelot"]
    if corrected is not None:
        camelot = corrected["camelot"] or camelot
        if corrected["bpm"]:
            features, raw_sections = _at_corrected_tempo(
                features, raw_sections, row["bpm"], corrected["bpm"]
            )
            bpm = corrected["bpm"]
    bar_starts = features["bar_starts"]
    beats = features["beats"]
    sections = refine_sections(raw_sections, lines, beats[bar_starts])
    return SongInfo(
        id=row["id"],
        path=row["path"],
        artist=row["artist"] or "Unknown artist",
        title=row["title"] or "Untitled",
        genre=row["genre"],
        family=genre_family(row["genre"]),
        duration=row["duration"],
        bpm=bpm,
        beats=beats,
        bar_starts=bar_starts,
        beats_per_bar=row["beats_per_bar"],
        constant_tempo=bool(row["constant_tempo"]),
        grid_confidence=row["grid_confidence"],
        sections=sections,
        camelot=camelot,
        key_confidence=row["key_confidence"],
        lufs=row["lufs"],
        peak_db=row["peak_db"],
        energy=row["energy"],
        energy_bars=features["energy_bars"].astype(np.float32),
        low_share_bars=features["low_share_bars"].astype(np.float32),
        lines=lines,
        vocals_known=vocals_known,
        instrumental=instrumental,
        chroma_bars=features["chroma_bars"].astype(np.float32),
        rms_db_bars=features["rms_db_bars"].astype(np.float32),
        mfcc_bars=features["mfcc_bars"].astype(np.float32),
        **_rhythm(features, bar_starts.size),
        **_extra_bars(features, bar_starts.size),
    )


def _rhythm(features: dict, bars: int) -> dict:
    """The drum pattern and swing, when both are here and fit the song's bars; otherwise none,
    which the planner reads as no opinion."""
    pattern, swing = features.get("pattern_bars"), features.get("swing_bars")
    if pattern is None or swing is None:
        return {}
    if pattern.ndim != 2 or pattern.shape != (bars, 32) or swing.shape != (bars,):
        return {}
    return {"pattern_bars": pattern.astype(np.float32), "swing_bars": swing.astype(np.float32)}


def _extra_bars(features: dict, bars: int) -> dict:
    """Optional 1-D per-bar arrays (`EXTRA_BAR_ARRAYS`) when present and matching the song's bar
    count."""
    out: dict[str, np.ndarray] = {}
    for name in EXTRA_BAR_ARRAYS:
        arr = features.get(name)
        if arr is not None and getattr(arr, "shape", None) == (bars,):
            out[name] = arr.astype(np.float32)
    return out
