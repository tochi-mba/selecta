"""Tone match (`render.tone_match`), the first finishing pass (`finish`).

Two records mastered years apart rarely agree on how much bass and treble they carry (Pestana et
al., AES 2013: genres differ by more than 10 dB at the top, and spectra have flattened over the
decades), so a blend can turn muddy or thin for the bars both play. The research
(docs/research/dj-craft-2.md, "Tone matching") sets the numbers used here:

- Compare A's last 4 to 8 bars with B's first 4 to 8 (as many as the overlap is long), each the
  median of its loud bars (`SongInfo.tone`), from the per-bar tone facts `tone_low_bars` and
  `tone_high_bars`: dB below 200 Hz, and from 2.5 to 11 kHz, against 200 Hz to 2.5 kHz. These
  are the renderer's own three bands, so the correction lands where it was measured.
- Correct B by half the difference (`SHARE`; a mastering match EQ defaults far lower still),
  held within -3 and +1.5 dB. Cuts are preferred: band boosts are heard at 1 to 3 dB, cuts only
  at 7 to 10, and a boost is given only with the headroom for it (`BOOST_MARGIN_DB` under the
  clip's -1.1 dB true-peak ceiling).
- B's low and high curves are multiplied (`render.script.product`, never replaced) through the
  overlap, then eased back to exactly 1.0 one beat before the clip ends, at most 0.5 dB a bar
  (total change matters more than its slope: about 3.5 dB over 2 s is just heard, Oberfeld
  2014), from the overlap's end when the clip has room, else from inside the overlap. A clip is
  never made longer, so where it is short the correction is smaller (0.5 dB a bar of room).

Device parity is automatic: the pass only draws curves, which both engines already play, and
the browser measures the same tone facts (web/src/dsp/analysis/features.ts) and sends them as
numbers. A song without tone facts (measured before they existed) gets no correction.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np

from selecta.analysis.song import SongInfo
from selecta.render.script import Curve, Part, TransitionScript, product

if TYPE_CHECKING:
    from selecta.planner_core.variations import Variation

SHARE = 0.5
"""How much of the difference B is moved toward A."""
MOST_CUT_DB = -3.0
MOST_BOOST_DB = 1.5
EASE_DB_PER_BAR = 0.5
"""The fastest B's tone eases back to its own."""
LEAST_DB = 0.25
"""A smaller correction is not worth drawing (or splitting B into bands for)."""
FEWEST_BARS, MOST_BARS = 4, 8
"""Bars each side is judged over: the overlap's length, held within these."""
CEILING_DB = -1.1
"""The clip limiter's true-peak ceiling."""
BOOST_MARGIN_DB = 1.0
"""A boost keeps this much under the ceiling, as the drop lift's does."""
META_KEY = "tone_match"
"""Where the pass records what it did, in dB per band, for the seam's report."""


def _bars(song: SongInfo, seconds: float) -> int:
    bar = song.period * max(song.beats_per_bar, 1)
    return int(np.clip(round(seconds / bar), FEWEST_BARS, MOST_BARS)) if bar > 0 else FEWEST_BARS


def correction(a_db: float, b_db: float, boost_room: float, share: float = SHARE) -> float:
    """B's correction for one band, in dB: `share` of the way to A (half, as standard), within
    the limits, a boost only as far as `boost_room` allows, and nothing below `LEAST_DB`."""
    wanted = float(np.clip(-share * (b_db - a_db), MOST_CUT_DB, MOST_BOOST_DB))
    if wanted > 0.0:
        wanted = min(wanted, max(boost_room, 0.0))
    return wanted if abs(wanted) >= LEAST_DB else 0.0


def eased(db: float, start: float, end: float) -> Curve:
    """A gain of `db` held up to `start`, then eased evenly in dB to exactly 1.0 at `end`, and
    1.0 after. A point every half second or so keeps the ease even in dB, not only in gain."""
    steps = max(2, math.ceil((end - start) / 0.5))
    points = [
        (start + (end - start) * k / steps, 10.0 ** (db * (1.0 - k / steps) / 20.0))
        for k in range(steps)
    ]
    points.append((end, 1.0))
    return Curve(points)


def _matched(part: Part, low: Curve | None, high: Curve | None) -> Part:
    return replace(
        part,
        low=product(part.low, low) if low is not None else part.low,
        high=product(part.high, high) if high is not None else part.high,
    )


def apply(script: TransitionScript, a: SongInfo, b: SongInfo) -> TransitionScript:
    """`script` with B's bass and treble eased toward A's through the overlap and back to its
    own before the clip ends; the script as it was when there is nothing to match (a cut, a stem
    layer, a song without tone facts, no room to ease back, or tones already close)."""
    start, end = float(script.overlap[0]), float(script.overlap[1])
    layers = [script.b, *(part for part in script.extras if part.follows_b)]
    if end - start <= 1e-3 or any(part.stem is not None for part in layers):
        return script
    bars = _bars(b, end - start)
    a_last = a.bar_at(float(script.a.warp.source_at(min(end, script.a.output_end))))
    b_first = b.bar_at(float(script.b.warp.source_at(max(start, script.b.output_start))))
    a_tone = a.tone(a_last - bars + 1, a_last + 1)
    b_tone = b.tone(b_first, b_first + bars)
    if a_tone is None or b_tone is None:
        return script
    bar = b.period * max(b.beats_per_bar, 1)
    back = script.duration - b.period  # one beat before the clip ends
    room = (back - start) / bar if bar > 0 else 0.0
    if room <= 0.0:
        return script
    boost_room = CEILING_DB - (b.peak_db + b.gain_db) - BOOST_MARGIN_DB
    varied = _variation(a, b, a_tone, b_tone)
    share = SHARE if varied is None else float(varied["share"])
    found = []
    for a_db, b_db in zip(a_tone, b_tone, strict=True):
        db = correction(a_db, b_db, boost_room, share)
        # back to 1.0 no faster than EASE_DB_PER_BAR: a short clip gets a smaller correction
        db = float(np.clip(db, -EASE_DB_PER_BAR * room, EASE_DB_PER_BAR * room))
        found.append(db if abs(db) >= LEAST_DB else 0.0)
    low_db, high_db = found
    if low_db == 0.0 and high_db == 0.0:
        return script

    def curve(db: float) -> Curve | None:
        if db == 0.0:
            return None
        ease = abs(db) / EASE_DB_PER_BAR * bar
        return eased(db, max(start, min(end, back - ease)), back)

    low, high = curve(low_db), curve(high_db)
    extras = [_matched(part, low, high) if part.follows_b else part for part in script.extras]
    meta = {**script.meta, META_KEY: {"low_db": round(low_db, 2), "high_db": round(high_db, 2)}}
    if varied is not None:
        from selecta.planner_core import variations

        meta = variations.recorded(meta, varied)
    return replace(script, b=_matched(script.b, low, high), extras=extras, meta=meta)


def _variation(
    a: SongInfo, b: SongInfo, a_tone: Sequence[float], b_tone: Sequence[float]
) -> Variation | None:
    """The match's variation (`vary.tone_match`, `variations.blends.tone_match`) from the widest
    gap between the two songs' bands and whether their genre family changes, or None with the
    flag off."""
    from selecta.planner_core import variations
    from selecta.planner_core.variations import blends

    if not variations.vary_on("tone_match"):
        return None
    gap = max(abs(float(b_db) - float(a_db)) for a_db, b_db in zip(a_tone, b_tone, strict=True))
    return blends.tone_match(gap, a.family != b.family)


__all__ = ["META_KEY", "apply", "correction", "eased"]
