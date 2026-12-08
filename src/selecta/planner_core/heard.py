"""Where a listener hears a transition script's seam (`heard_seam`).

A script's `overlap` is when both songs sound, and the audit and the engines read it. The dev
tools (a listening reel, `selecta mix`, a seam's preview) want the second the ear goes to: where A
hands over, which a move that cuts records as `meta["cut"]`. For most moves the two are the same
second. Vocals out's are not: its overlap starts where A's band falls away, so the audit weighs B
against A as it played in full (fd2d8c46), and its cut is the end of A's phrase, where B lands
after A's voice has had its stretch alone. A mashup's cut is where its overlap starts, or a beat
before it when A's voice comes in on a pickup.
"""

from __future__ import annotations

import math
import numbers

from selecta.render.script import TransitionScript


def heard_seam(script: TransitionScript) -> float:
    """The second of `script` a listener hears as its seam: the cut its move records, else where
    the two songs start to sound together. A cut that isn't a second inside the script is not
    read."""
    cut = script.meta.get("cut")
    number = isinstance(cut, numbers.Real) and not isinstance(cut, bool)
    if number and math.isfinite(cut) and 0.0 <= cut <= script.duration:
        return float(cut)
    return float(script.overlap[0])


__all__ = ["heard_seam"]
