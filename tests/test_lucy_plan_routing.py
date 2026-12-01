"""ADR-0480 rule 3: each plan has one first choice and steps down in order."""

import pytest

from selecta.ai.registry import BUILTIN_ID, DEFAULT_DEPLOYMENTS, DEFAULT_ROUTING, RequestClass


@pytest.mark.parametrize(
    ("tier", "chain"),
    [
        ("free", ("haiku-low", BUILTIN_ID)),
        ("standard", ("sonnet-medium", "haiku-medium", BUILTIN_ID)),
    ],
)
def test_each_request_class_uses_the_same_plan_model_and_fallbacks(tier, chain):
    assert DEFAULT_ROUTING[tier] == {kind.value: [chain[0]] for kind in RequestClass}
    deployments = {deployment.id: deployment for deployment in DEFAULT_DEPLOYMENTS}
    for current, fallback in zip(chain[:-1], chain[1:], strict=True):
        assert deployments[current].fallback_id == fallback


def test_premium_routes_by_kind_and_each_of_its_models_falls_back_down():
    # since 2026-11-30 (docs/verification/2026-11-30-lucy-premium-routing.md)
    assert DEFAULT_ROUTING["premium"] == {
        "quick": ["haiku-low"], "everyday": ["sonnet-medium"], "planning": ["sonnet-medium"],
        "deep_plan": ["opus-high"],
    }
    deployments = {deployment.id: deployment for deployment in DEFAULT_DEPLOYMENTS}
    chain = ("opus-high", "sonnet-medium", "haiku-medium", BUILTIN_ID)
    for current, fallback in zip(chain[:-1], chain[1:], strict=True):
        assert deployments[current].fallback_id == fallback
