"""Exits made from the song's own audio: the backspin (`move.backspin`) and the reverse swell
(`move.reverse_reverb`).

The plan (docs/research/dj-craft-2.md, "Creative exits"):

- Backspin: on beat 4 of A's phrase end the record is stopped and thrown backwards, reading back
  over up to `SPIN_BEATS_BACK` beats with a low-pass sweep against aliasing (`dsp.backspin`), and
  B lands on the next 1 while the spin's fading tail is still running, so no gap opens. Only for
  a tempo gap of 8% or more or a change of genre family, and at most once an hour
  (`techniques.MIN_SECONDS_APART`).
- Reverse swell: B's first beat reversed through a room (`dsp.reverse_swell`, the room of
  `dsp.reverb_tail`), reversed back, high-passed, ending exactly on B's landing, under 2 seconds
  long. Keyed on B's first downbeat, so it needs no lyrics; A makes a little room in its mids and
  highs while it rises.

Each names its effect in the script's `meta["fx"]` and `meta["requires"]` (`render.script`), so a
reader or engine that can't play it refuses the script instead of dropping the effect. Both
engines play them (render/engine.py, web/src/dsp/render/engine.ts).
"""

from __future__ import annotations

import numpy as np

from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core import variations
from selecta.planner_core.recipes.exits import _AFTER_SECONDS, _DECLICK, _lead_in
from selecta.render.script import FX_KEY, Curve, Part, TransitionScript, Warp, require

SAMPLE_RATE = 44_100
"""`config.SAMPLE_RATE`, which the planner core may not import (tools/planner_core_pure.py);
tests/test_spins.py keeps the two equal."""
SPIN_GAP = 0.08
"""The smallest tempo gap a backspin is for, when the two songs share a genre family."""
SPIN_BEATS_BACK = 3.0
"""How many of A's beats the spin reads back over in its one beat: about three times real speed
on average, nine at its fastest."""
SPIN_MOST_SECONDS_BACK = 2.4
"""So a slow song's spin is never a long rewind squeezed into one beat."""
SPIN_TAIL_SHARE = 1.0 / 3.0
"""How far past B's landing the spin runs on, as a share of one of A's beats. The spin's last
quarter fades out as the platter slows (`dsp.backspin`), so a spin that ended on B's landing left
a gap of near silence before it, and the owner heard it ("a nanosecond of silence can be heard",
reel dj-craft-1, clip 06). Running the spin a third of a beat on puts that fading quarter under
B's first beat instead."""

SWELL_MOST_SECONDS = 1.95
"""How long the swell may rise for: under the 2 seconds the research allows."""
SWELL_BAR_SHARE = 0.9
"""A swell rises over about this share of one of B's bars, where that fits."""
SWELL_DAMPING = 0.45
SWELL_WET = 0.5
"""The swell's top, its last half beat, about 6 dB under B's first beat (`dsp.reverse_swell`)."""
SWELL_HIGHPASS_HZ = 400.0
SWELL_ROOM = (0.7, 0.6)
"""A's mids and highs at the landing, eased down while the swell rises, so it is heard over A."""
SWELL_QUIET_START = 0.6
"""B's first bar has to carry at least this share of B's usual energy, or the swell is a whisper."""


def _spin_gap(a: SongInfo, b: SongInfo) -> float:
    return abs(a.bpm / b.bpm - 1.0)


def _swell_seconds(decay_seconds: float) -> float:
    """How long `dsp.reverse_swell` rises for: the room's length (`dsp.room_response`)."""
    return (int(decay_seconds * 1.5 * SAMPLE_RATE) + int(0.015 * SAMPLE_RATE)) / SAMPLE_RATE


def _swell_decay(b: SongInfo, share: float = SWELL_BAR_SHARE) -> float:
    """The room's decay, so the swell rises over `share` of one of B's bars (most of one, as
    standard) and stays under 2 s."""
    bar = b.period * b.beats_per_bar
    longest = (SWELL_MOST_SECONDS - 0.015) / 1.5
    return float(min(longest, share * bar / 1.5))


def backspin(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int = 0, **options
) -> TransitionScript | None:
    """A spun backwards from beat 4 of its phrase end, then B on the next downbeat, the spin's
    fading tail running on under B's first beat (`SPIN_TAIL_SHARE`). With `vary.backspin` on, the
    spin's length, throw, hand drag and landing are the pair's own (`variations.exits.backspin`):
    a spin that would not fit is made as standard instead."""
    if _spin_gap(a, b) < SPIN_GAP and a.family == b.family:
        return None
    lead = _lead_in(a, exit_cue)
    beat = a.period
    varied = variations.choose("backspin", a, b, exit_cue, entry_cue, bars)
    if varied is not None:
        made = _varied_spin(a, b, exit_cue, entry_cue, lead, varied)
        if made is not None:
            return made
    spin_start = lead - beat
    if spin_start < beat:
        return None
    back = min(SPIN_BEATS_BACK * beat, SPIN_MOST_SECONDS_BACK, spin_start - 0.05)
    cut = lead
    spin_end = cut + SPIN_TAIL_SHARE * beat
    b_start = cut - _DECLICK * 1.5
    script = TransitionScript(
        style="backspin",
        duration=cut + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, spin_end + _DECLICK * 2),
            gain=Curve([(spin_end - _DECLICK * 2, 1.0), (spin_end + _DECLICK, 0.0)]),
        ),
        b=Part(
            song=b,
            warp=Warp.identity(
                b_start, entry_cue.time - _DECLICK * 1.5, _AFTER_SECONDS + _DECLICK * 1.5
            ),
            gain=Curve([(b_start, 0.0), (cut - _DECLICK * 0.25, 1.0)]),
        ),
        overlap=(cut, spin_end),
        meta={
            "cut": cut,
            "spin_start": spin_start,
            FX_KEY: {"backspin": {"start": spin_start, "end": spin_end, "back": back}},
        },
    )
    return require(script, "backspin")


def _varied_spin(
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    lead: float,
    varied: variations.Variation,
) -> TransitionScript | None:
    """The backspin as `varied` says: `spin_beats` of A's beats long (and its tail), reading
    `throw` of A's beats back for each beat of spin (`SPIN_BEATS_BACK` is today's), a hand `drag`
    first (`dsp.backspin`), and B fading in `pickup_beats` of its own beats early so its pickup
    is heard, the whole spin moved that much earlier with it. None where it doesn't fit."""
    beat = a.period
    spin_beats = float(varied["spin_beats"])
    throw = float(varied["throw"])
    drag = float(varied["drag"])
    early = float(varied["pickup_beats"]) * b.period
    cut = lead - early
    spin_start = cut - spin_beats * beat
    if spin_start < beat:
        return None
    most = SPIN_MOST_SECONDS_BACK * spin_beats * throw / SPIN_BEATS_BACK
    back = min(throw * spin_beats * beat, most, spin_start - 0.05)
    spin_end = cut + SPIN_TAIL_SHARE * beat
    b_start = cut - _DECLICK * 1.5
    spin: dict = {"start": spin_start, "end": spin_end, "back": back}
    if drag > 0.0:
        spin["drag"] = drag
    script = TransitionScript(
        style="backspin",
        duration=lead + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, spin_end + _DECLICK * 2),
            gain=Curve([(spin_end - _DECLICK * 2, 1.0), (spin_end + _DECLICK, 0.0)]),
        ),
        b=Part(
            song=b,
            warp=Warp.identity(
                b_start,
                entry_cue.time - early - _DECLICK * 1.5,
                _AFTER_SECONDS + early + _DECLICK * 1.5,
            ),
            gain=Curve([(b_start, 0.0), (cut - _DECLICK * 0.25, 1.0)]),
        ),
        overlap=(cut, spin_end),
        meta=variations.recorded(
            {"cut": cut, "spin_start": spin_start, FX_KEY: {"backspin": spin}}, varied
        ),
    )
    if drag > 0.0:
        require(script, "spin_drag")
    return require(script, "backspin")


def reverse_reverb(
    a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int = 0, **options
) -> TransitionScript | None:
    """B's first beat swelling in backwards out of a room, ending on B's landing. With
    `vary.reverse_reverb` on, how long it rises, how much of B is reversed, the room's colour and
    how far A steps back are the pair's own (`variations.exits.reverse_reverb`)."""
    if not _strong_start(b, entry_cue):
        return None
    lead = _lead_in(a, exit_cue)
    varied = variations.choose("reverse_reverb", a, b, exit_cue, entry_cue, bars)
    if varied is not None and _swell_seconds(_swell_decay(b, varied["rise_share"])) > lead - 0.1:
        varied = None
    decay = _swell_decay(b) if varied is None else _swell_decay(b, varied["rise_share"])
    rise = _swell_seconds(decay)
    if rise > lead - 0.1:
        return None
    cut = lead
    swell_from = cut - rise
    mids, highs = SWELL_ROOM if varied is None else (varied["room_mids"], varied["room_highs"])
    swell = {
        "at": cut,
        "beat": b.period,
        "decay_seconds": decay,
        "damping": SWELL_DAMPING,
        "wet": SWELL_WET,
        "return_highpass_hz": SWELL_HIGHPASS_HZ,
    }
    if varied is not None:
        swell["beat"] = b.period * float(varied["source_beats"])
        swell["damping"] = float(varied["damping"])
        swell["return_highpass_hz"] = float(varied["return_hz"])
    b_start = cut - _DECLICK * 1.5
    script = TransitionScript(
        style="reverse_reverb",
        duration=cut + _AFTER_SECONDS,
        a=Part(
            song=a,
            warp=Warp.identity(0.0, exit_cue.time - lead, lead + _DECLICK * 2),
            gain=Curve([(cut - _DECLICK * 0.25, 1.0), (cut + _DECLICK, 0.0)]),
            mid=Curve([(swell_from, 1.0), (cut, mids)]),
            high=Curve([(swell_from, 1.0), (cut, highs)]),
        ),
        b=Part(
            song=b,
            warp=Warp.identity(
                b_start, entry_cue.time - _DECLICK * 1.5, _AFTER_SECONDS + _DECLICK * 1.5
            ),
            gain=Curve([(b_start, 0.0), (cut - _DECLICK * 0.25, 1.0)]),
        ),
        overlap=(cut, cut),
        meta=variations.recorded(
            {"cut": cut, "swell_from": swell_from, FX_KEY: {"reverse_reverb": swell}}, varied
        ),
    )
    return require(script, "reverse_reverb")


def _strong_start(b: SongInfo, entry_cue: Cue) -> bool:
    """Whether B's first bar has enough in it to make a swell of: at least `SWELL_QUIET_START`
    of B's usual bar energy (with no measure, yes)."""
    energy = b.energy_bars
    if energy is None or energy.size == 0 or not 0 <= entry_cue.bar < energy.size:
        return True
    usual = float(np.median(energy))
    return usual <= 0.0 or float(energy[entry_cue.bar]) >= SWELL_QUIET_START * usual


def backspin_fit(a: SongInfo, b: SongInfo, bars: int, gap: float) -> float:
    """A reset for a jump: wanted more the further apart the tempos are (`Recipe.fit`)."""
    tempo = _spin_gap(a, b)
    return 0.70 + (0.06 if tempo >= 0.12 else 0.0) + (0.03 if a.family != b.family else 0.0)


def backspin_bonus(
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    bars: int,
    gap: float,
    blend_gap: float,
    playbook: object | None,
) -> float:
    """A spin belongs on a phrase line, into something that lands (`Recipe.bonus`)."""
    bonus = 0.0
    if a.phrase_starts().get(exit_cue.bar, 0.0) >= 0.6:
        bonus += 0.04
    if entry_cue.kind in {"drop", "chorus"} or b.arrival_at(entry_cue.time):
        bonus += 0.04
    return bonus


def reverse_reverb_fit(a: SongInfo, b: SongInfo, bars: int, gap: float) -> float:
    """A riser: best into a lift in energy, fine anywhere B starts strongly (`Recipe.fit`)."""
    return 0.70 if b.energy > a.energy else 0.62


def reverse_reverb_bonus(
    a: SongInfo,
    b: SongInfo,
    exit_cue: Cue,
    entry_cue: Cue,
    bars: int,
    gap: float,
    blend_gap: float,
    playbook: object | None,
) -> float:
    """Reverse reverb sits right before a vocal phrase, or a chorus or drop (`Recipe.bonus`)."""
    bonus = 0.0
    voice = b.vocal_activity_at(entry_cue.bar)
    if voice is not None and voice >= 0.45:
        bonus += 0.07
    if entry_cue.kind in {"drop", "chorus"}:
        bonus += 0.03
    return bonus


__all__ = [
    "backspin",
    "backspin_bonus",
    "backspin_fit",
    "reverse_reverb",
    "reverse_reverb_bonus",
    "reverse_reverb_fit",
]
