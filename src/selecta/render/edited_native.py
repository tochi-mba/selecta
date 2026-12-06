"""Song edits on samples (`planner.song_edits`): a song played as spans of itself, and the joins
an export makes between the parts of a mix.

An edit (`planner_core.song_edits.PlayMap`) is the song's own seconds as spans in the order they
play, between where the seam into the song handed over and where the seam out of it begins. Each
join between two spans is a 10 ms equal-power crossfade centred on the downbeat: the outgoing span
plays `n - h` samples past its cut and fades out, the incoming one starts `h` samples before its
landing and fades in, with `n = round(0.01 * rate)` and `h = floor(n / 2)`, and the gains are
`cos` and `sin` of a quarter turn at each sample's middle, `(k + 0.5) / n`. The heard length is
exactly the sum of the spans. `edited` is the same arithmetic, sample for sample and in float32,
as the browser's `web/src/engine/playMap.ts editedChannels` (and the live playback in
`engine/schedulerEdits.ts` makes the same joins on the sound card's clock), so an exported edit
is the edit that was heard.

`overlap_join` is how the exports put a mix's parts together (`render.setmix.render_set`; the
hosted export's worker, `workers.export_join`, streams the same rule): each part already carries
the samples its join overlaps, and each join crossfades the last `n` samples of one part with the
first `n` of the next, linearly for a rendered seam (the player's `renderedJoins`, `trunc(0.03 *
rate)` samples from `linspace(1, 0, n)`) or equal-power for an edit, and for a hand-off whose
render failed: the player's three-second fallback fade (`fade_samples`), the next song starting
from its first sample as the one before plays its last three seconds.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

EDIT_RAMP_SECONDS = 0.01
SEAM_RAMP_SECONDS = 0.03
FADE_RAMP_SECONDS = 3.0
"""The player's fallback fade where a hand-off failed (`web/src/dsp/crossfade.ts`
`FALLBACK_FADE_SECONDS`, played by `engine/scheduler.ts fadeInto`): the next song starts this long
before the one before it ends, one rising and the other falling, equal-power."""
LINEAR = "linear"
EQUAL_POWER = "equal_power"


def js_round(value: float) -> int:
    """JavaScript's `Math.round` (half up), which the browser uses for every sample position."""
    return math.floor(value + 0.5)


def ramp_samples(rate: int) -> int:
    """Samples in one edit join: 441 at 44.1 kHz, 480 at 48 kHz (playMap.ts `rampSamples`)."""
    return js_round(EDIT_RAMP_SECONDS * rate)


def seam_samples(rate: int) -> int:
    """Samples in one rendered seam's join: 1,323 at 44.1 kHz (renderedSeam.ts `joinSamples`)."""
    return math.trunc(SEAM_RAMP_SECONDS * rate)


def fade_samples(rate: int) -> int:
    """Samples in one failed hand-off's fade: 132,300 at 44.1 kHz."""
    return js_round(FADE_RAMP_SECONDS * rate)


def equal_power(count: int) -> tuple[np.ndarray, np.ndarray]:
    """The outgoing and incoming gains of one edit join, at each sample's middle, in float32."""
    t = (np.arange(count, dtype=np.float64) + 0.5) / count
    return (
        np.cos((math.pi / 2) * t).astype(np.float32),
        np.sin((math.pi / 2) * t).astype(np.float32),
    )


def linear(count: int) -> tuple[np.ndarray, np.ndarray]:
    """The outgoing and incoming gains of one seam join: 1 to 0 and 0 to 1 over its samples."""
    if count <= 1:
        return np.zeros(count, np.float32), np.ones(count, np.float32)
    up = (np.arange(count, dtype=np.float64) / (count - 1)).astype(np.float32)
    return (np.float32(1.0) - up).astype(np.float32), up


def _read(audio: np.ndarray, first: int, last: int) -> np.ndarray:
    """Samples `first` to `last` of `audio` (frames by channels), silence outside it."""
    count = max(0, last - first)
    out = np.zeros((count, audio.shape[1]), dtype=np.float32)
    lo, hi = max(0, first), min(audio.shape[0], last)
    if hi > lo:
        out[lo - first : hi - first] = audio[lo:hi]
    return out


def edited(
    audio: np.ndarray,
    rate: int,
    spans: Sequence[Sequence[float]],
    start: float,
    end: float,
    *,
    before: int = 0,
    after: int = 0,
) -> np.ndarray:
    """The song from `start` to `end` (its own seconds) through the edit's `spans`, as frames by
    channels in float32: `start` before the first span's end, `end` after the last span's start
    (module notes). `before` and `after` read that many more samples before the first span and
    after the last, for the joins with the parts around the song."""
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim == 1:
        audio = audio[:, None]
    count = len(spans)
    bounds = [
        (start if index == 0 else float(span[0]), end if index == count - 1 else float(span[1]))
        for index, span in enumerate(spans)
    ]
    n = ramp_samples(rate)
    half = n // 2
    down, up = equal_power(n)
    pieces: list[np.ndarray] = []
    for index, (lo, hi) in enumerate(bounds):
        first = js_round(lo * rate) - (half if index > 0 else before)
        last = js_round(hi * rate) + (n - half if index < count - 1 else after)
        pieces.append(_read(audio, first, last))
    made = pieces[0]
    for piece in pieces[1:]:
        made = _crossfade(made, piece, n, down, up)
    return made


def _crossfade(
    out: np.ndarray, part: np.ndarray, n: int, down: np.ndarray, up: np.ndarray
) -> np.ndarray:
    """`out` then `part`, the last `n` samples of one over the first `n` of the other."""
    n = min(n, out.shape[0], part.shape[0])
    if n <= 0:
        return np.concatenate((out, part))
    merged = out[-n:] * down[-n:, None] + part[:n] * up[:n, None]
    return np.concatenate((out[:-n], merged.astype(np.float32), part[n:]))


def overlap_join(
    parts: Sequence[np.ndarray], joins: Sequence[tuple[int, str] | None]
) -> np.ndarray:
    """The parts one after the other, `joins[i]` saying how part `i` meets part `i + 1`: `None`
    for straight after, or `(n, LINEAR | EQUAL_POWER)` for a crossfade of the last `n` samples of
    one with the first `n` of the next (each part already holds those samples)."""
    if not parts:
        return np.zeros((0, 2), dtype=np.float32)
    out = np.asarray(parts[0], dtype=np.float32)
    for part, how in zip(parts[1:], joins, strict=True):
        part = np.asarray(part, dtype=np.float32)
        if how is None or how[0] <= 0:
            out = np.concatenate((out, part))
            continue
        n, kind = how
        down, up = equal_power(n) if kind == EQUAL_POWER else linear(n)
        out = _crossfade(out, part, n, down, up)
    return out


__all__ = [
    "EDIT_RAMP_SECONDS",
    "EQUAL_POWER",
    "FADE_RAMP_SECONDS",
    "LINEAR",
    "SEAM_RAMP_SECONDS",
    "edited",
    "equal_power",
    "fade_samples",
    "js_round",
    "linear",
    "overlap_join",
    "ramp_samples",
    "seam_samples",
]
