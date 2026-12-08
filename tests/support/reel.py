"""Helpers that test_reel.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

import numpy as np

from selecta.planner_core.recipes.acapella import acapella_out
from selecta.render.engine import Rendered
from support.dj_craft_mashup import _cue, _pair


def _vocals_out():
    """Vocals out, rendered as silence: its overlap starts where A's band falls away, a bar or
    two before its cut, where B lands on A's exit cue (bar 24)."""
    a, b = _pair()
    script = acapella_out(a, b, _cue(a, 24), _cue(b, 16, "chorus"), 0)
    assert script is not None
    quiet = np.zeros((4800, 2), dtype=np.float32)
    return a, b, Rendered(script, quiet, quiet, quiet)
