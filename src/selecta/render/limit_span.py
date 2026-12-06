"""Where a clip's limiter may act: only where the clip is more than one song as it plays alone.

Songs play at `SongInfo.gain_db`, which holds a song's loudest sample at -1 dBFS, while the clip
limiter holds true peaks to -1.1 dBTP (`dsp.limit`). Limiting a whole clip therefore turned down
the peaks of the native song at each end of it, and the level stepped where the player joined
the clip to the song (audit C12, docs/research/engine-audit-2026-12.md). Now the limiter acts only
on the stretch this module finds, and its gain is exactly 1 at the clip's edges (`dsp.limit`'s
`span` and `edge`), so each end of the clip is the song itself and the joins meet level.

The stretch is read from the script alone, so both engines find the same samples
(web/src/dsp/render/limitSpan.ts). It covers every output second where:

- two layers sound at once (the parts' heard warps meet; the script's overlap);
- a part is changed from the song as it plays alone: a fader, EQ or band curve away from 1, a
  filter, a key move, a duck, an extra layer (a stem or a voice), a vinyl brake;
- an echo or wash is sent, and on until its tail has died (the repeats `dsp.echo_tail` makes, the
  room `dsp.room_response` makes).

Its first and last second are widened by `PAD` for the zero-phase filters' ringing and the pocket
nudge. The audit's true peak reads the same stretch, less the edges where the limiter lets go
(`governed`), because a song's own peaks outside it are what the player plays anyway.
"""

from __future__ import annotations

import numpy as np

from selecta.config import SAMPLE_RATE
from selecta.render import dsp
from selecta.render.script import Curve, Part, TransitionScript

PAD = 0.05
"""Seconds added at each end of the stretch for filter ringing and the pocket nudge."""
JOIN_SECONDS = 0.03
"""The player's join at each end of a clip (`engine.in_context`, renderedSeam.ts): the limiter's
gain is exactly 1 over it."""
RELEASE_MS = 80.0
"""`dsp.limit`'s release: the limiter's look-ahead and its ease back to 1 near the edges."""
_FLAT = 1e-9
_ECHO_QUIET = 0.01
"""`dsp.echo_tail` makes repeats while their level is above this."""
_ROOM_PREDELAY = 0.015
"""`dsp.room_response`: its pre-delay, then 1.5 times the decay."""


def _deviates(curve: Curve, value: float, first: float, last: float) -> tuple[float, float] | None:
    """The stretch of [first, last] where `curve` is away from `value` (held flat beyond its
    first and last points, as `Curve.sample` is), or None where it never is."""
    times, values = curve.times.tolist(), curve.values.tolist()
    away = [abs(v - value) > _FLAT for v in values]
    if not any(away):
        return None
    if away[0]:
        start = first
    else:
        start = times[away.index(True) - 1]
    if away[-1]:
        end = last
    else:
        end = times[len(away) - away[::-1].index(True)]
    start, end = max(start, first), min(end, last)
    return (start, end) if end > start else None


def _echo_seconds(part: Part) -> float:
    """How long the echo rings past its send: `dsp.echo_tail` stops at the same 1%, each repeat
    exactly a delay later, so this is the tail itself. Measured on the rendered tails, the span
    ends 47 to 49 ms past the last sample within 100 dB of the tail's peak: `PAD`, less the
    zero-phase filters' ringing (tests/test_limit_span_tails.py; T-20261204-2b28)."""
    echo = part.echo
    if echo is None:
        return 0.0
    repeats = 0
    gain = echo.wet
    while gain > _ECHO_QUIET and repeats < 10_000:
        repeats += 1
        gain *= echo.feedback
    return repeats * echo.delay_seconds


def _wash_seconds(part: Part) -> float:
    wash = part.wash
    return 0.0 if wash is None else wash.decay_seconds * 1.5 + _ROOM_PREDELAY


def _heard(part: Part) -> tuple[float, float]:
    warp = part.heard_warp
    return float(warp.output[0]), float(warp.output[-1])


def _changed(part: Part, duration: float) -> list[tuple[float, float]]:
    """Where `part` is not the song as it plays alone."""
    first, last = _heard(part)
    found: list[tuple[float, float]] = []
    for curve in (part.gain, part.low, part.mid, part.high):
        stretch = _deviates(curve, 1.0, first, last)
        if stretch is not None:
            found.append(stretch)
    if part.highpass is not None or part.lowpass is not None:
        found.append((first, last))
    if part.key_move is not None:
        found.append((first, min(last, float(part.key_move.back))))
    if part.low_duck is not None:
        found.append((float(part.low_duck.start), float(part.low_duck.end)))
    for effect, send, ring in (
        (part.echo, part.echo_send, _echo_seconds(part)),
        (part.wash, part.wash_send, _wash_seconds(part)),
    ):
        if effect is None or send is None:
            continue
        stretch = _deviates(send, 0.0, first, last)
        if stretch is not None:
            found.append((stretch[0], min(duration, stretch[1] + ring)))
    return found


def span(script: TransitionScript) -> tuple[float, float] | None:
    """Output seconds the limiter may act on, or None where the clip is only ever one song as it
    plays alone."""
    duration = float(script.duration)
    parts = [script.a, script.b, *script.extras]
    heard = [_heard(part) for part in parts]
    found: list[tuple[float, float]] = []
    start, end = (float(t) for t in script.overlap)
    if end > start:
        found.append((start, end))
    for i, (first_i, last_i) in enumerate(heard):
        for first_j, last_j in heard[i + 1 :]:
            if min(last_i, last_j) > max(first_i, first_j):
                found.append((max(first_i, first_j), min(last_i, last_j)))
    for part in parts:
        found += _changed(part, duration)
    # an extra layer (a stem lane, a voice) is never the song as it plays alone
    found += heard[2:]
    brake = script.meta.get("vinyl_brake")
    if isinstance(brake, (list, tuple)) and len(brake) == 2:
        found.append((float(brake[0]), float(brake[1])))
    found = [(a, b) for a, b in found if b > a]
    if not found:
        return None
    lo = max(0.0, min(a for a, _ in found) - PAD)
    hi = min(duration, max(b for _, b in found) + PAD)
    return (lo, hi) if hi > lo else None


def samples(script: TransitionScript, count: int) -> tuple[int, int]:
    """`span` as samples of a clip `count` long: (first, one past the last); (0, 0) for none."""
    found = span(script)
    if found is None:
        return 0, 0
    lo = min(count, max(0, int(round(found[0] * SAMPLE_RATE))))
    hi = min(count, max(lo, int(round(found[1] * SAMPLE_RATE))))
    return lo, hi


def join_samples() -> int:
    """The player's join, in samples (`engine._SEAM_SECONDS`)."""
    return int(JOIN_SECONDS * SAMPLE_RATE)


def hold_samples(release_ms: float = RELEASE_MS) -> int:
    """`dsp.limit`'s window: odd, at least 3."""
    return max(3, int(release_ms / 1000 * SAMPLE_RATE)) | 1


def limit(script: TransitionScript, mixed: np.ndarray) -> np.ndarray:
    """The clip `mixed` limited only where it mixes, its ends left exactly as they are."""
    return dsp.limit(
        mixed,
        release_ms=RELEASE_MS,
        span=samples(script, mixed.shape[0]),
        edge=join_samples(),
    )


def governed(script: TransitionScript, count: int) -> tuple[int, int]:
    """The samples where the limiter holds every peak to its ceiling: the span, less the edges
    where its gain is eased back to exactly 1. (0, 0) for none."""
    lo, hi = samples(script, count)
    edge = join_samples() + hold_samples()
    first, last = max(lo, edge), min(hi, count - edge)
    return (first, last) if last > first else (0, 0)


__all__ = [
    "JOIN_SECONDS",
    "PAD",
    "RELEASE_MS",
    "governed",
    "hold_samples",
    "join_samples",
    "limit",
    "samples",
    "span",
]
