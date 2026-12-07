"""Reading numbers out of JSON and stored rows (a real, finite number, or nothing), and saying a
count of songs in words.

`True` is an `int` to Python but never a number here, and NaN and the infinities are refused.
Standard library only, so workers can import it.
"""

from __future__ import annotations

import math
from typing import Any


def is_finite_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def finite_or_none(value: Any) -> float | None:
    """`value` as a float when it is a finite number, else None."""
    return float(value) if is_finite_number(value) else None


def js_round(value: float) -> int:
    """JavaScript's `Math.round` (half up), which the browser uses for every sample position."""
    return math.floor(value + 0.5)


def songs_word(count: int | None) -> str:
    """"1 song", "2 songs", and "0 songs" for no count."""
    return "1 song" if count == 1 else f"{count or 0} songs"
