"""Both modes name the product as people see it: SelectaDJ.

Lucy's fixed instructions and the evaluation subject's system prompt pick their opening by
`SELECTA_MODE`; the rules after it are the same in both modes, and so is the product's name.
The Cloud API and worker gateway publish their OpenAPI titles as SelectaDJ.
"""

from __future__ import annotations

import re
from pathlib import Path

from selecta.ai import eval_subject
from selecta.lucy import cloud_prompt, context

ROOT = Path(__file__).resolve().parents[1]


def test_lucy_says_selectadj_in_both_modes(monkeypatch):
    monkeypatch.delenv("SELECTA_MODE", raising=False)
    local = context.invariant()
    assert local == context.INVARIANT
    assert "inside SelectaDJ, a local auto-DJ for one person's own music library." in local
    assert not re.search(r"Selecta(?!DJ)", local)
    monkeypatch.setenv("SELECTA_MODE", "cloud")
    cloud = context.invariant()
    assert cloud == context.CLOUD_INVARIANT
    assert cloud.startswith("You are Lucy, the mix-making helper inside SelectaDJ")
    assert "local auto-DJ" not in cloud
    # Everything after the opening sentence is the same rules in both modes.
    assert cloud.split("music library.", 1)[1] == local.split("music library.", 1)[1]


def test_the_evaluation_prompt_follows_the_mode(monkeypatch):
    monkeypatch.delenv("SELECTA_MODE", raising=False)
    assert eval_subject.system_prompt() == eval_subject.SYSTEM
    assert eval_subject.SYSTEM.startswith("You are Lucy, the DJ assistant in SelectaDJ. ")
    monkeypatch.setenv("SELECTA_MODE", "cloud")
    assert eval_subject.system_prompt() == eval_subject.CLOUD_SYSTEM
    assert eval_subject.CLOUD_SYSTEM.startswith("You are Lucy, the DJ assistant in SelectaDJ. ")
    assert eval_subject.CLOUD_SYSTEM.endswith(eval_subject.SYSTEM.split("SelectaDJ.", 1)[1])


def test_cloud_services_title_themselves_selectadj():
    api = (ROOT / "src" / "selecta" / "api_cloud.py").read_text("utf-8")
    gateway = (ROOT / "src" / "selecta" / "gateway_cloud.py").read_text("utf-8")
    assert 'FastAPI(title="SelectaDJ API"' in api
    assert re.search(r'FastAPI\(\s*title="SelectaDJ Worker Gateway"', gateway)


def test_lucys_cloud_prompt_gives_her_no_count_and_no_model_to_repeat():
    """ADR-0484 rule 4, ADR-0485 rule 4: Lucy is never described in turns, counts or by model
    name, whichever allowance the account is on, so neither block of her prompt holds one."""
    for block in (cloud_prompt.INSTRUCTIONS, cloud_prompt.INSTRUCTIONS_WINDOWS):
        assert not re.search(r"\b\d+ (?:\w+ )?turns\b", block)
        assert not re.search(r"\b(Haiku|Sonnet|Opus|Claude|Anthropic)\b", block)
        assert "never give a number of turns" in block.lower()
        assert "never name the ai model" in block.lower()
    assert "a share for each month" in cloud_prompt.INSTRUCTIONS
    assert "five-hour session" in cloud_prompt.INSTRUCTIONS_WINDOWS


def test_lucys_cloud_prompt_falls_back_to_the_prices_stripe_is_given():
    """Lucy's prices come from `billing.live_prices` each turn (tests/test_cloud_lucy_facts.py).
    With nothing read from Stripe she is told the built-in ones, which are the figures
    `STRIPE_TEST_CATALOG` creates in Stripe and the plan cards fall back to."""
    catalogue = (ROOT / "setup_cloud_catalog.py").read_text("utf-8")
    block = catalogue[
        catalogue.index("STRIPE_TEST_CATALOG = {") : catalogue.index(
            "STRIPE_BUSINESS_TEST_CATALOG = {"
        )
    ]
    monthly = dict(re.findall(r'"(standard|premium)":.*?"month": (\d+)', block, flags=re.S))
    assert set(monthly) == {"standard", "premium"}
    for plan, pence in monthly.items():
        price = f"{int(pence) // 100}.{int(pence) % 100:02d}"
        assert f"{plan.capitalize()} (GBP {price} a month)" in cloud_prompt.INSTRUCTIONS
