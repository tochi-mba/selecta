"""Helpers that test_lucy_cloud_limits.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from cloud_party import auth

from selecta.ai import allowance, gateway, spend
from selecta.ai.registry import RequestClass, Tier
from selecta.persistence import transaction
from support.lucy_cloud import (
    fixture_lucy,  # noqa: F401
)

USED_TURNS = "used this month's share of Lucy"


AI_LIMIT = "monthly limit on Lucy's AI"


def usage(party, token: str) -> dict:
    """The turns meter as Lucy's settings page gets it."""
    answer = party.client.get("/api/account/lucy", headers=auth(token))
    assert answer.status_code == 200, answer.text
    return answer.json()["usage"]


def spend_all(party, token: str, tier: Tier) -> None:
    """Put the account at its plan's monthly dollar ceiling without using a turn."""
    workspace = party.workspaces[token]
    with transaction(party.engine, workspace) as conn:
        month = allowance.month_key(gateway.db_now(conn), "UTC")
        allowance.record_usage(
            conn, workspace, month, RequestClass.EVERYDAY, tokens_in=0, tokens_out=0,
            cost_usd=spend.TIER_LIMITS[tier].monthly_cost_ceiling_usd,
        )
