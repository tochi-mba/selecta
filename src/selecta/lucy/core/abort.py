"""Stopping a plan that is running: the one place the Lucy core touches WeftAI's abort module.

`weftai._abort` is private upstream: the leading underscore says so, and `weftai` does not
re-export it. A host still needs it, because the `signal` that `runtime.execute` accepts can only
be made by this `AbortController`. So it is imported here and nowhere else in the core or in a
profile built on the core. When upstream renames it or makes it public, this is the one line
that changes.

Abort listeners run on the thread that calls `abort()` (`weftai/_abort.py`, `dispatch_abort`), so
call it from the event loop that is running the plan, or hand it over with
`loop.call_soon_threadsafe(controller.abort)`.
"""

from __future__ import annotations

from weftai._abort import AbortController, AbortError, AbortSignal, is_abort_like

__all__ = ["AbortController", "AbortError", "AbortSignal", "is_abort_like"]
