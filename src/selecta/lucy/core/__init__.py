"""The Lucy core: what local, Cloud and venue Lucy share, on one WeftAI runtime.

A model writes a plan of named steps; WeftAI validates it against a profile's typed operations
and runs it; the host owns permission tiers and activity cards. This package is the part of that
which is the same for every profile:

- `bundle`: `Builder` collects a profile's operations and `build()` freezes them into a
  `Bundle` (operations, tiers, card titles and families), which makes runtimes and the tool text.
- `port`: `TurnCtx`, the only things a hook or an operation may rely on from a turn.
- `cards`: the activity card payloads and the runtime hooks that emit them.
- `abort`: the one import of WeftAI's private abort controller.

- `routing`: which page slice of a bundle a turn is shown and which kind of model answers it,
  on `weftai.decisions` (ADR-0490 phase 4).

Nothing in this package keeps state at module level. There is no shared tier table: each
profile's tiers are its bundle's own (local `tools.bundle()`, Cloud `cloud_ops.bundle()`, venue
`venue_bundle.bundle()`).
"""

from __future__ import annotations

from selecta.lucy.core.abort import AbortController, AbortError, AbortSignal, is_abort_like
from selecta.lucy.core.bundle import BoundText, Builder, Bundle, text_hash
from selecta.lucy.core.cards import card_payload, hooks, started_payload, status_of
from selecta.lucy.core.port import TurnCtx

__all__ = [
    "AbortController",
    "AbortError",
    "AbortSignal",
    "BoundText",
    "Builder",
    "Bundle",
    "TurnCtx",
    "card_payload",
    "hooks",
    "is_abort_like",
    "started_payload",
    "status_of",
    "text_hash",
]
