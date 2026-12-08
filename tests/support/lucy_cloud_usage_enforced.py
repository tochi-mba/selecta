"""Helpers that test_lucy_cloud_usage_enforced.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import lucy_cloud_paths
import pytest
import sqlalchemy as sa
from cloud_party import ALICE, CAROL

from selecta.ai import usage_mode
from selecta.ai.usage_mode import WINDOWS_FLAG
from selecta.ai.usage_schema import lucy_usage_state
from selecta.flags.matching import Rule, RuleKind
from selecta.flags.rules import RuleSnapshot
from selecta.lucy.providers import ScriptedProvider
from selecta.persistence import db_now, transaction
from support.lucy_cloud import (
    converse,
    events,
    fixture_lucy,  # noqa: F401
    script,
    send,
    snapshot,
)

PLANS = {ALICE: "premium", CAROL: "free"}


@pytest.fixture(name="windows")
def fixture_windows(lucy):
    """Alice and Carol switched to the new allowance; Bob left on turns."""
    lucy_cloud_paths.use("+lucy.usage_shadow")
    ids = [lucy.workspaces[ALICE], lucy.workspaces[CAROL]]
    rule = Rule(RuleKind.WORKSPACES, {"ids": ids, "on": True})
    lucy.app.state.flag_rules = RuleSnapshot(1, {WINDOWS_FLAG: (rule,)})
    for token in (ALICE, CAROL):
        workspace = lucy.workspaces[token]
        with transaction(lucy.engine, workspace) as conn:
            now = db_now(conn)
            usage_mode.set_cutover(conn, workspace, at=now - 10, plan_id=PLANS[token], now=now)
    return lucy


def spend(party, token: str, *, session: bool = False, week: bool = False) -> None:
    """Use up a window by writing what admission reads, as settled turns would have."""
    workspace = party.workspaces[token]
    values = {}
    if week:
        values["week_used"] = lucy_usage_state.c.week_limit
    with transaction(party.engine, workspace) as conn:
        if session:
            now = db_now(conn)
            values.update(session_seq=lucy_usage_state.c.session_seq + 1,
                          session_ends_at=now + 3600,
                          session_used=lucy_usage_state.c.session_limit)
        conn.execute(sa.update(lucy_usage_state)
                     .where(lucy_usage_state.c.workspace_id == workspace).values(**values))


def say(party, token: str, text: str, reply: str = "Done.") -> dict:
    script(party, [{"chunks": [reply]}])
    conversation = converse(party, token)
    assert send(party, token, conversation, text).status_code == 200
    message = snapshot(party, token, conversation)["messages"][-1]
    return {"message": message, "events": events(party, token, conversation)}


def limit_of(turn: dict) -> dict | None:
    return (turn["message"].get("meta") or {}).get("limit")


class Listening(ScriptedProvider):
    """A scripted model that keeps the system prompt it was given."""

    def __init__(self, steps):
        super().__init__(steps)
        self.systems: list[list[str]] = []

    async def turn(self, system, messages, tools, on_text):
        self.systems.append(list(system))
        return await super().turn(system, messages, tools, on_text)
