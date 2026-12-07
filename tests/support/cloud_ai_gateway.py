"""Helpers that test_cloud_ai_gateway.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import pytest

from selecta.ai import registry
from selecta.ai.gateway import (
    finish_turn,
    plan_turn,
)
from selecta.ai.registry import (
    RequestClass,
    Tier,
)
from selecta.ai.runs import Outcome
from selecta.ai.spend import PlatformPolicy
from selecta.persistence import transaction

Q, E, P, D = (RequestClass(name) for name in ("quick", "everyday", "planning", "deep_plan"))


POLICY = PlatformPolicy(daily_cap_usd=25.0, monthly_cap_usd=500.0, alert_percents=())


@pytest.fixture(name="engine")
def fixture_engine(cloud_engine):
    with transaction(cloud_engine) as conn:
        registry.seed_defaults(conn)
    return cloud_engine


def plan(engine, workspace="w", tier=Tier.STANDARD, request_class=P, **options):
    options.setdefault("policy", POLICY)
    with transaction(engine, workspace) as conn:
        return plan_turn(conn, workspace_id=workspace, tier=tier, request_class=request_class,
                         prompt_version="prompt-1", tool_schema_version="tools-1", **options)


def finish(engine, turn, outcome=Outcome.COMPLETED, **tokens):
    with transaction(engine, turn.workspace_id if hasattr(turn, "workspace_id") else None) as conn:
        return finish_turn(conn, turn, outcome=outcome, policy=POLICY, **tokens)
