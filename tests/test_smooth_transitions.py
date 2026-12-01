"""The planner's and audit's parts of the "Smooth DJ mix transitions" research: drops from the bar
arrays (analysis.drops), the phrase-grid fit and no chorus-into-intro (planner.phrase_offsets), the
style trajectory (planner.style_trajectory), spaced moments (planner.moments), and the kick-lag and
switch-step measurements the audit keeps on every seam."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from selecta import flags
from selecta.analysis.song import SongInfo
from selecta.audit.checks import kick_lag_ms, switch_step_lu
from selecta.config import SAMPLE_RATE
from selecta.planner_core import beam
from selecta.planner_core.choose import _peak_into_intro, phrase_offset_fit
from selecta.planner_core.fit import TimbreSpace


def song(
    sections: list[tuple[int, int, str]],
    energy: list[float] | None = None,
    low: list[float] | None = None,
    *,
    camelot: str = "8A",
    level: float = 0.5,
    mfcc: np.ndarray | None = None,
    duration: float = 200.0,
    song_id: int = 1,
) -> SongInfo:
    bars = sections[-1][1]
    beats = np.arange(bars * 4 + 1) * 0.5
    return SongInfo(
        id=song_id, path="x", artist=f"Artist {song_id}", title="t", genre="house", family="dance",
        duration=duration, bpm=120.0, beats=beats, bar_starts=np.arange(bars + 1) * 4,
        beats_per_bar=4, constant_tempo=True, grid_confidence=0.9,
        sections=[{"start_bar": s, "end_bar": e, "label": label, "energy": 0.5, "group": i,
                   "chorus_prob": 0.9 if label == "chorus" else 0.1}
                  for i, (s, e, label) in enumerate(sections)],
        camelot=camelot, key_confidence=0.9, lufs=-14.0, peak_db=-2.0, energy=level,
        energy_bars=np.array(energy if energy is not None else [0.5] * bars, dtype=np.float32),
        low_share_bars=np.array(low if low is not None else [0.3] * bars, dtype=np.float32),
        mfcc_bars=mfcc,
    )


@pytest.fixture
def flag_set():
    def use(spec: str) -> None:
        flags.use(spec)

    yield use
    flags.use(None)


def test_a_drop_is_a_loud_section_after_quieter_bars_with_its_kick_and_bass_back():
    # intro 8 bars, break 8 bars (quiet, little low end), then the drop comes in loud with bass
    energy = [0.4] * 8 + [0.3] * 8 + [0.75] * 16
    low = [0.25] * 8 + [0.15] * 8 + [0.4] * 16
    dropped = song([(0, 8, "intro"), (8, 16, "break"), (16, 32, "chorus")], energy, low)
    assert dropped.drop_start_bars() == [16]
    # loud again but the low end never came back: a chorus, not a drop
    flat = song([(0, 8, "intro"), (8, 16, "break"), (16, 32, "chorus")], energy, [0.25] * 32)
    assert flat.drop_start_bars() == []


def test_a_song_with_a_drop_is_left_only_after_its_first_drop_has_played(flag_set):
    energy = [0.4] * 8 + [0.3] * 8 + [0.75] * 16 + [0.5] * 32
    low = [0.25] * 8 + [0.15] * 8 + [0.4] * 16 + [0.3] * 32
    sections = [(0, 8, "intro"), (8, 16, "break"), (16, 32, "verse"), (32, 64, "verse")]
    flag_set("+analysis.drops")
    track = song(sections, energy, low, duration=400.0)
    assert all(cue.time >= track.bar_time(32) for cue in track.exit_cues(min_played=10.0))
    assert any(cue.kind == "drop" and cue.bar == 16 for cue in track.entry_cues(min_remaining=10.0))


def test_phrase_grids_score_by_the_level_they_still_agree_at():
    a = song([(0, 64, "verse")])
    b = song([(0, 64, "verse")])
    assert phrase_offset_fit(a, b, 32, 0) == 1.0
    assert phrase_offset_fit(a, b, 16, 0) == 0.8
    assert phrase_offset_fit(a, b, 24, 0) == 0.5
    assert phrase_offset_fit(a, b, 4, 0) == 0.2
    assert phrase_offset_fit(a, b, 2, 0) == 0.0


def test_a_chorus_is_never_left_while_the_next_song_is_still_in_its_intro():
    a = song([(0, 16, "verse"), (16, 32, "chorus"), (32, 48, "outro")])
    b = song([(0, 16, "intro"), (16, 32, "verse")])
    assert _peak_into_intro(a, b, 32, 8)  # leaving A's chorus, B only 8 bars into its intro
    assert not _peak_into_intro(a, b, 32, 16)  # B's verse has begun
    assert not _peak_into_intro(a, b, 16, 8)  # leaving A's verse


def _timbre(*values: float) -> np.ndarray:
    row = np.zeros(20, dtype=np.float32)
    row[1 : 1 + len(values)] = values
    return np.tile(row, (4, 1))


def test_the_set_keeps_its_heading_and_is_pulled_back_toward_the_middle():
    library = [
        song([(0, 8, "verse")], mfcc=_timbre(x, 0.0), song_id=i)
        for i, x in enumerate([-2, -1, 0, 1, 2, 3])
    ]
    space = TimbreSpace.fit(library)
    assert space is not None
    previous, current = library[2], library[3]  # moving up the first coefficient
    onward = space.trajectory_fit(previous, current, library[4])
    back = space.trajectory_fit(previous, current, library[1])
    far = space.trajectory_fit(previous, current, library[5])
    assert onward > back
    assert onward > far  # the centre's pull: not straight on to the edge


def test_a_key_lift_is_a_moment_only_when_due_at_a_peak():
    quiet = song([(0, 8, "verse")], camelot="8A", level=0.4, duration=200.0)
    lifted = song([(0, 8, "verse")], camelot="10A", level=0.7, duration=200.0, song_id=2)
    higher = song([(0, 8, "verse")], camelot="12A", level=0.9, song_id=3)
    just_had = [beam.PlannedSong(quiet, None, ""), beam.PlannedSong(lifted, "bass_swap_blend", "")]
    opening = [beam.PlannedSong(quiet, None, "")]

    def pull(path, current, nxt):
        return beam._moment_delta(path, current, nxt, 0.9, "slow_burn", [1.0])

    assert pull(just_had, lifted, higher) < 0  # a moment two minutes ago: out of turn
    assert pull(opening, quiet, lifted) > 0  # none yet, at a peak: wanted
    assert pull(opening, quiet, quiet) == 0  # not a lift: nothing either way


def _kicks(seconds: float, phase: float, bpm: float = 120.0) -> np.ndarray:
    audio = np.zeros((int(seconds * SAMPLE_RATE), 2), dtype=np.float32)
    t = np.arange(int(0.15 * SAMPLE_RATE)) / SAMPLE_RATE
    thump = (0.8 * np.sin(2 * np.pi * 60 * t) * np.exp(-t / 0.05)).astype(np.float32)
    at = phase
    while at < seconds:
        start = int(at * SAMPLE_RATE)
        end = min(start + thump.size, audio.shape[0])
        audio[start:end] += thump[: end - start, None]
        at += 60.0 / bpm
    return audio


def test_the_audit_measures_how_far_b_kicks_land_behind_a():
    a = _kicks(12.0, 0.25)
    b = _kicks(12.0, 0.25 + 0.012)
    overlap = SimpleNamespace(overlap=(2.0, 10.0))
    rendered = SimpleNamespace(script=overlap, a_dry=a, b_dry=b, audio=a + b)
    assert kick_lag_ms(rendered) == pytest.approx(12.0, abs=1.0)
    quiet = SimpleNamespace(script=overlap, a_dry=a, b_dry=np.zeros_like(a), audio=a)
    assert kick_lag_ms(quiet) is None


def test_the_audit_measures_the_level_step_at_the_switch():
    audio = np.concatenate([_kicks(6.0, 0.25) * 0.5, _kicks(6.0, 0.25)])
    rendered = SimpleNamespace(script=SimpleNamespace(overlap=(2.0, 6.0)), audio=audio)
    assert switch_step_lu(rendered) == pytest.approx(6.0, abs=0.5)
