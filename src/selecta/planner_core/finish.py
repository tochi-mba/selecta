"""The finishing pass: one post-pass over every script a recipe makes.

Every recipe from `recipes.all_recipes` and every word move (`styles.wordplay`) hands its script
through `finish`, so a craft that applies to any move is written once and every studio plays it.
The passes run in a fixed order, each only with its flag on:

1. `tone_match` (`render.tone_match`): B's bass and treble eased toward A's through the overlap.
2. `drop_lift` (`planner.drop_lift`): the low end killed before B's drop and slammed back on it.
3. `low_duck` (`render.low_duck`): A's low end ducked under each of B's kicks.
4. `shaped_exit` (`audit.entry_before_shaping`): where a filter drop, drop swap or loop roll
   starts to thin A, written down so the entry level check reads A before it. No sound changes.

A pass multiplies a curve the recipe drew (`render.script.product`) and never replaces it, so the
recipe's own shape and every earlier pass are kept. A pass that adds an effect an engine has to
know lists it in `meta["requires"]` (`render.script.require`). With every craft flag off a script
comes out exactly as the recipe made it.

A pass that needs the mix so far (the drop lift spaces its kill-slams with the technique ledger,
`techniques`) reads `mix()`, which a planning loop sets with `in_mix` around the scripts it makes;
outside one, `mix()` is an empty mix.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from selecta import flags
from selecta.analysis.song import SongInfo
from selecta.planner_core import drop_lift, low_duck, shaped_exit, tone_match
from selecta.planner_core.techniques import Recent
from selecta.render.script import TransitionScript

PASSES = (
    ("render.tone_match", tone_match),
    ("planner.drop_lift", drop_lift),
    ("render.low_duck", low_duck),
    ("audit.entry_before_shaping", shaped_exit),
)
"""Each pass's flag and module, in the order they run. A module's `apply(script, a, b)` returns
the finished script."""


@dataclass(frozen=True)
class Mix:
    """The mix a script is made for, as far as a planning loop knows it: its transitions so far
    (`techniques.Recent`, oldest first) and the second of the mix this one plays at."""

    recent: Recent = ()
    now: float | None = None


_MIX: contextvars.ContextVar[Mix | None] = contextvars.ContextVar(
    "selecta_finish_mix", default=None
)


def mix() -> Mix:
    """The mix the scripts being made now are for; an empty mix outside `in_mix`."""
    return _MIX.get() or Mix()


@contextlib.contextmanager
def in_mix(recent: Recent = (), now: float | None = None) -> Iterator[Mix]:
    """Scripts made inside this block are for a mix with these transitions so far."""
    found = Mix(tuple(recent), now)
    token = _MIX.set(found)
    try:
        yield found
    finally:
        _MIX.reset(token)


def finish(script: TransitionScript | None, a: SongInfo, b: SongInfo) -> TransitionScript | None:
    """`script` after every pass whose flag is on, in order; None stays None."""
    if script is None:
        return None
    for flag, module in PASSES:
        if flags.on(flag):
            script = module.apply(script, a, b)
    return script


_FINISHED: dict[Callable[..., Any], Callable[..., Any]] = {}


def finished[MakeFn: Callable[..., Any]](make: MakeFn) -> MakeFn:
    """`make`, whose first two arguments are songs A and B, with its script finished. The same
    function always gets the same wrapper, and a wrapper is never wrapped again, so a recipe from
    `all_recipes` compares equal across calls and no script is finished twice."""
    if getattr(make, "_finishes", False):
        return make
    try:
        return _FINISHED[make]  # type: ignore[return-value]
    except (KeyError, TypeError):
        pass

    @functools.wraps(make)
    def wrapper(a: SongInfo, b: SongInfo, *args: Any, **kwargs: Any) -> TransitionScript | None:
        return finish(make(a, b, *args, **kwargs), a, b)

    wrapper._finishes = True  # type: ignore[attr-defined]
    try:
        _FINISHED[make] = wrapper
    except TypeError:
        pass
    return wrapper  # type: ignore[return-value]


__all__ = ["PASSES", "Mix", "finish", "finished", "in_mix", "mix"]
