"""Helpers that test_lucy_cloud_actions.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from selecta.lucy import cloud_actions
from support.cloud_brain_routes import (
    fixture_cloud,  # noqa: F401
)


class Events:
    def __init__(self) -> None:
        self.seen: list[tuple[str, dict]] = []

    def emit(self, kind: str, payload: dict, *, plan: str | None = None,
             step: str | None = None) -> None:
        self.seen.append((kind, payload))


@dataclass
class Turn:
    """What `cloud_actions.after_plan` and the card hooks ask of a turn (`cloud_weft.PlanTurn`)."""

    job: Any
    data: Any
    runtime: Any
    bundle: Any
    events: Events
    session: str = "s"
    plan_id: str | None = None
    attempt: int = 1
    steps_run: int = 0
    auto_apply: bool = False
    finished_steps: set[str] = field(default_factory=set)
    said: dict[str, list[str]] = field(default_factory=dict)
    refusals: dict[str, str] = field(default_factory=dict)
    action_results: dict[str, dict] = field(default_factory=dict)
    action_outcomes: dict[str, dict] = field(default_factory=dict)
    cards: list[tuple[str, dict]] = field(default_factory=list)

    def emit(self, type: str, payload: dict, step: str | None = None) -> None:
        self.cards.append((type, payload))


def _plan(turn: Turn, steps: list[dict]) -> tuple[dict, str]:
    before = len(turn.data.ctx.proposed)
    result = asyncio.run(turn.runtime.execute({"steps": steps}, {
        "ctx": turn, "session": {"id": turn.session}, "allowWrites": True}))
    said = asyncio.run(cloud_actions.after_plan(turn, result, steps, before))
    return result, said
