"""The kick-keyed low duck as an engine plays it (`render.script.LowDuck`, flag `render.low_duck`).

While two songs share the low end, A's band below 200 Hz dips a few dB on each of B's kicks, so
two basses and two kicks never pile up in one band (docs/research/dj-craft-2.md, "Low-end
ducking"). The planner (`planner_core.low_duck`) predicts where B's kicks fall from B's beats and
drum pattern; this module finds the kicks themselves in B's audio and draws A's low-band gain.

Both engines run these exact steps (the browser's twin is web/src/dsp/render/duck.ts), with no
thresholds a rounding error could tip, so a device render ducks the same kicks by the same amount:

1. **Lined up or not.** Two kicks near 55 Hz only add when they land within a millisecond or two;
   9 ms apart they cancel. `dsp.onset_offset` measures how far B's onsets still sit from A's once
   B is nudged, over the duck's window (at least 4 s of it, centred), reaching 45 ms each way as
   the audit's beat check does: the nudge's own 20 ms reach can lock onto a wrong peak near zero
   when the grids are further apart than that. Within `ALIGNED` (2 ms) the duck plays. Further
   apart, or with no clear answer, sharing the low end would flam, so the low end changes hands
   outright on the duck's `swap` downbeat: A's band whole until then and gone after, B's gone
   until then and whole after, with an 8 ms declick (`SWAP_RAMP`). A duck with no `swap` is then
   left out and the recipe's curves play as drawn.
2. **Snap each kick.** A predicted hit (seconds of song B) is placed on the clip through B's warp,
   moved by B's nudge, and snapped to the sample within `SNAP_REACH` (15 ms) where B's low band
   (zero-phase lowpass at 200 Hz of B's placed, nudged mono) rises most: the energy in the 5 ms
   after a sample less the energy in the 5 ms before it (`RISE_WINDOW`), from one float64 running
   sum. With no rise at all there the prediction stands.
3. **Draw the gain.** Around each kick the dip reaches full depth `lead` early after a 3 ms attack
   (`ATTACK`), holds `hold` seconds and comes back over `release`; overlapping kicks take the
   deeper dip, never the sum. The depth eases in over `ramp` from `start` and out over `ramp` to
   `end`, and never goes past `LOW_DUCK_MOST_DB`. A's low band is multiplied by
   `10 ** (-depth_db * window * dip / 20)`; outside the window that is exactly 1.
"""

from __future__ import annotations

import numpy as np

from selecta.config import SAMPLE_RATE
from selecta.render import dsp
from selecta.render.script import LOW_DUCK_MOST_DB, Curve, LowDuck, Warp

ALIGNED = 0.002
"""Seconds: beats this close after the nudge let both low ends sound together."""
MEASURE_SECONDS = 4.0
"""The shortest stretch the alignment is measured over, as the pocket nudge's."""
MEASURE_REACH = 0.045
"""Seconds each way the alignment is searched over, as the audit's beat check reaches."""
SNAP_REACH = 662
"""Samples each side of a predicted kick searched for its rise: 15 ms."""
RISE_WINDOW = 220
"""Samples of low-band energy compared before and after a point: 5 ms."""
ATTACK = 0.003
"""Seconds from no dip to the full dip, which is reached `lead` before the kick."""
SWAP_RAMP = 0.008
"""Seconds the outright swap takes, ending `lead` before the downbeat, so it never clicks."""


def aligned(duck: LowDuck, placed_a: np.ndarray, placed_b: np.ndarray) -> bool:
    """Do A's and B's onsets sit within `ALIGNED` of each other over the duck's window?"""
    count = placed_a.shape[0]
    centre = (duck.start + duck.end) / 2.0
    half = max((duck.end - duck.start) / 2.0, MEASURE_SECONDS / 2.0)
    lo = max(0, int(max(centre - half, 0.0) * SAMPLE_RATE))
    hi = min(count, int((centre + half) * SAMPLE_RATE))
    if hi <= lo:
        return False
    lag = dsp.onset_offset(
        placed_a[lo:hi].mean(axis=1), placed_b[lo:hi].mean(axis=1), reach=MEASURE_REACH
    )
    return lag is not None and abs(lag) <= ALIGNED


def placed_hits(duck: LowDuck, b_warp: Warp, nudge: float) -> list[float]:
    """Each predicted kick (seconds of song B) as an output second of the clip: through B's warp,
    then moved by B's nudge (`engine._slide` reads B `nudge` seconds ahead)."""
    return [float(np.interp(hit, b_warp.source, b_warp.output)) - nudge for hit in duck.hits]


def snapped(duck: LowDuck, hits: list[float], placed_b: np.ndarray) -> list[float]:
    """Each kick moved to where B's low band rises most within `SNAP_REACH` of it."""
    count = placed_b.shape[0]
    pad = SNAP_REACH + 2 * RISE_WINDOW
    first = max(0, int(duck.start * SAMPLE_RATE) - pad)
    last = min(count, int(duck.end * SAMPLE_RATE) + pad)
    if last - first <= 2 * RISE_WINDOW + 16:
        return list(hits)
    low = dsp.zero_phase_lowpass(placed_b[first:last].mean(axis=1), dsp.LOW_SPLIT_HZ)
    energy = np.concatenate(([0.0], np.cumsum(low.astype(np.float64) ** 2)))
    size = low.shape[0]
    found = []
    for hit in hits:
        centre = int(round(hit * SAMPLE_RATE)) - first
        lo = max(centre - SNAP_REACH, RISE_WINDOW)
        hi = min(centre + SNAP_REACH, size - RISE_WINDOW)
        if hi < lo:
            found.append(hit)
            continue
        at = np.arange(lo, hi + 1)
        rise = (energy[at + RISE_WINDOW] - energy[at]) - (energy[at] - energy[at - RISE_WINDOW])
        best = int(np.argmax(rise))
        found.append(hit if rise[best] <= 0.0 else (first + lo + best) / SAMPLE_RATE)
    return found


def duck_gain(duck: LowDuck, hits: list[float], lo: int, hi: int) -> np.ndarray:
    """A's low-band gain for samples `lo` to `hi` (float64): the dips under `hits` (output
    seconds), scaled by the window's ease in and out."""
    times = np.arange(lo, hi, dtype=np.float64) / SAMPLE_RATE
    span = duck.end - duck.start
    ramp = min(duck.ramp, span / 2.0)
    if ramp > 0.0:
        window = np.clip(np.minimum((times - duck.start) / ramp, (duck.end - times) / ramp), 0, 1)
    else:
        window = ((times >= duck.start) & (times <= duck.end)).astype(np.float64)
    dip = np.zeros(hi - lo, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        for hit in hits:
            down = hit - duck.lead
            rise_from = down - ATTACK
            up = hit + duck.hold
            back = up + duck.release
            first = max(lo, int(np.floor(rise_from * SAMPLE_RATE)))
            last = min(hi, int(np.ceil(back * SAMPLE_RATE)) + 1)
            if last <= first:
                continue
            x = times[first - lo : last - lo]
            shape = np.where(
                x <= rise_from,
                0.0,
                np.where(
                    x < down,
                    (x - rise_from) / ATTACK,
                    np.where(x <= up, 1.0, np.where(x < back, (back - x) / duck.release, 0.0)),
                ),
            )
            np.maximum(dip[first - lo : last - lo], shape, out=dip[first - lo : last - lo])
    depth = min(max(duck.depth_db, 0.0), LOW_DUCK_MOST_DB)
    return 10.0 ** (-depth * window * dip / 20.0)


def swapped(
    duck: LowDuck, swap: float, low_a: np.ndarray, low_b: np.ndarray, a_curve: Curve, b_curve: Curve
) -> tuple[np.ndarray, np.ndarray]:
    """The low end traded outright on `swap` (an output second) through the duck's window: A's
    band at its level where the window opens until the swap, B's at its level where the window
    closes from it."""
    count = low_a.shape[0]
    lo = max(0, int(np.ceil(duck.start * SAMPLE_RATE)))
    hi = min(count, int(np.floor(duck.end * SAMPLE_RATE)) + 1)
    if hi <= lo:
        return low_a, low_b
    keep_a = float(np.interp(duck.start, a_curve.times, a_curve.values))
    keep_b = float(np.interp(duck.end, b_curve.times, b_curve.values))
    to = swap - duck.lead
    since = to - SWAP_RAMP
    times = np.arange(lo, hi, dtype=np.float64) / SAMPLE_RATE
    a_share = np.where(times <= since, 1.0, np.where(times < to, (to - times) / SWAP_RAMP, 0.0))
    low_a = low_a.copy()
    low_b = low_b.copy()
    low_a[lo:hi] = (keep_a * a_share).astype(np.float32)
    low_b[lo:hi] = (keep_b * (1.0 - a_share)).astype(np.float32)
    return low_a, low_b


def low_ends(
    duck: LowDuck,
    placed_a: np.ndarray,
    placed_b: np.ndarray,
    a_curve: Curve,
    b_curve: Curve,
    b_warp: Warp,
    nudge: float,
) -> tuple[np.ndarray | None, np.ndarray | None]:
    """A's and B's low-band gains with the duck played (float32, one per sample), or None for a
    side that keeps its curve as drawn. `placed_b` is B placed and nudged by `nudge` seconds."""
    count = placed_a.shape[0]
    if not aligned(duck, placed_a, placed_b):
        if duck.swap is None:
            return None, None
        swap = float(np.interp(duck.swap, b_warp.source, b_warp.output)) - nudge
        return swapped(
            duck,
            swap,
            a_curve.sample(count, SAMPLE_RATE),
            b_curve.sample(count, SAMPLE_RATE),
            a_curve,
            b_curve,
        )
    hits = snapped(duck, placed_hits(duck, b_warp, nudge), placed_b)
    low_a = a_curve.sample(count, SAMPLE_RATE)
    lo = max(0, int(duck.start * SAMPLE_RATE))
    hi = min(count, int(duck.end * SAMPLE_RATE) + 1)
    if hi > lo:
        low_a[lo:hi] = (low_a[lo:hi] * duck_gain(duck, hits, lo, hi)).astype(np.float32)
    return low_a, None


__all__ = [
    "ALIGNED",
    "ATTACK",
    "MEASURE_REACH",
    "RISE_WINDOW",
    "SNAP_REACH",
    "SWAP_RAMP",
    "aligned",
    "duck_gain",
    "low_ends",
    "placed_hits",
    "snapped",
    "swapped",
]
