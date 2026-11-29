"""What one turn gives the runtime: the only things a hook or an operation may rely on.

Each profile (local, Cloud, venue) has its own context object for a turn. The core never
imports one of them; it only asks that the object looks like `TurnCtx`. An operation reads its
data through `run.ctx.data`, the profile's data port, so the same operation code can run against
a local SQLite library or a Cloud workspace without knowing which.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from selecta.lucy.core.bundle import Bundle


@runtime_checkable
class TurnCtx(Protocol):
    """One turn of one conversation, as the hooks and the operations see it."""

    steps_run: int
    """Steps started in this turn so far, across every plan. The before hook adds one."""

    finished_steps: set[str]
    """Step ids whose final card the after hook already emitted. The host emits the final card
    for every other step of the plan (failed, skipped, cancelled) once the plan returns, and
    clears the set before the next plan."""

    attempt: int
    """Which try at this turn: 1, or more when the turn was retried. Cards carry it."""

    data: Any
    """The profile's data port. Operations read and write only through it."""

    bundle: Bundle
    """The operations, tiers and card words this turn runs with."""

    def emit(self, type: str, payload: dict, step: str | None = None) -> None:
        """Append one event to the turn's durable log (`step.started`, `step.completed`, ...)."""
        ...
