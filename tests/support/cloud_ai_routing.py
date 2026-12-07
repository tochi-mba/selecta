"""Helpers that test_cloud_ai_routing.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from selecta.ai.registry import (
    BUILTIN_ID,
    Deployment,
    Prices,
    Provider,
    Tier,
)


def hosted(deployment_id: str, min_tier: Tier = Tier.FREE, **changes) -> Deployment:
    values = dict(
        id=deployment_id, provider=Provider.ANTHROPIC, model_id=f"model-{deployment_id}",
        min_tier=min_tier, capabilities=frozenset({"streaming", "tools", "structured_output"}),
        max_input_tokens=10_000, max_output_tokens=1_000, max_tool_cycles=4,
        per_turn_cost_cap_usd=0.05, prices=Prices(1.0, 5.0), concurrency=4,
        fallback_id=BUILTIN_ID, secret_ref="env:TEST_KEY",
    )
    values.update(changes)
    return Deployment(**values)
