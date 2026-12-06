"""Nothing that can change elsewhere is typed into Cloud Lucy's words (ADR-0490 task 6).

Her instructions for the plain tools (`cloud_prompt.instructions`) and for the plan path
(`cloud_prompt.plan_instructions`) are templates filled from `cloud_facts.Facts` and
`cloud_cansee.CanSee`. The templates themselves (`STATIC_TEXT`) must hold no price, no device
count, no plan name, no Lucy level name and no day of the month, or the words could go stale.
"""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from selecta.lucy import cloud_cansee, cloud_facts, cloud_ops, cloud_prompt

FACTS = cloud_facts.defaults()
PLAIN_TOOLS = [spec["name"] for spec in cloud_prompt.TOOL_SPECS]
TYPED = {
    "cloud_prompt": cloud_prompt.STATIC_TEXT,
    "cloud_cansee": cloud_cansee.STATIC_TEXT,
}


@pytest.mark.parametrize("module", sorted(TYPED))
def test_no_price_count_plan_name_or_day_is_typed_into_the_wording(module):
    typed = TYPED[module]
    assert typed.strip()
    assert "GBP" not in typed and chr(163) not in typed and chr(8212) not in typed
    assert not re.search(r"\d+(?:\.\d+)? a (?:month|year)", typed)
    assert not re.search(r"\b\d+ (?:devices?|plays?|rooms?)\b", typed)
    assert not re.search(r"\b\d+(?:st|nd|rd|th)\b", typed), "a reset day is typed in"
    for plan in FACTS.plans:
        assert not re.search(rf"\b{re.escape(plan.label)}\b", typed), plan.label
        assert plan.lucy_level not in typed
    assert not re.search(r"\b(Haiku|Sonnet|Opus|Claude|Anthropic)\b", typed)
    assert not re.search(r"\b\d+ (?:\w+ )?(?:turns|messages|tokens|units)\b", typed)


def test_the_new_wording_is_part_of_the_typed_text_that_is_checked():
    for name in ("_PLAN_STEPS", "_PLAN_NO_IDS", "_PLAN_ONE", "_PLAN_NAMES", "_PLAN_LOOK_UP",
                 "_PLAN_PLANS", "_PLAN_NEVER_PLAY", "_MEASURED", "_PRIVACY"):
        assert getattr(cloud_prompt, name) in cloud_prompt.STATIC_TEXT, name
    assert cloud_cansee._SEE in cloud_cansee.STATIC_TEXT
    assert cloud_prompt.PROMPT_VERSION == "cloud-lucy-11"
    assert cloud_prompt.PLAN_PROMPT_VERSION not in ("", cloud_prompt.PROMPT_VERSION)


def test_the_filled_in_facts_do_reach_the_plain_instructions():
    told = cloud_prompt.instructions(FACTS)
    own = FACTS.plan()
    assert f"The person is on {own.label}." in told
    for plan in FACTS.plans:
        assert plan.label in told and f'"{plan.lucy_level}" on {plan.label}' in told
    assert told == cloud_prompt.INSTRUCTIONS
    assert cloud_prompt.instructions(FACTS, cloud_cansee.for_account(FACTS)) == told


def blocks(text: str) -> list[str]:
    return text.split("\n\n")


def test_the_plan_instructions_share_every_block_that_is_not_about_tools():
    plain, plan = blocks(cloud_prompt.instructions(FACTS)), blocks(
        cloud_prompt.plan_instructions(FACTS))
    assert len(plain) == len(plan)
    shared = [block for block in plain if block in plan]
    starts = [block.split(":")[0].split(",")[0] for block in shared]
    assert starts[0].startswith("You are Lucy")
    for name in ("Big changes need a yes first", "Devices and the present", "Buttons",
                 "Privacy", "Safety", "Style"):
        assert name in starts, name
    told = "\n\n".join(plan)
    for tool in PLAIN_TOOLS:
        assert tool not in told, tool
    for words in ("plans.list", "account.me", '"$mix"', '"$id"'):
        assert words not in "\n\n".join(plain), words


def test_the_plan_instructions_say_how_to_write_a_plan():
    told = cloud_prompt.plan_instructions(FACTS)
    for words in ('writing "$id" where a reference goes', '"$id[2]"',
                  '"$mix" is always there with no step', "remembered names",
                  "Prefer one plan per round", "Never write or invent a song id",
                  "look it up with plans.list", "use account.me"):
        assert words in told, words
    named = set(re.findall(r"\b(?:plans|account|proposals|tracks|mix|mixes)\.[a-zA-Z]+\b", told))
    assert {"plans.list", "account.me", "proposals.new", "proposals.change"} <= named
    assert named <= {op.name for op in cloud_ops.bundle().operations}
    # the facts paragraph is short: prices, level names and device counts are looked up
    assert "GBP" not in told
    for plan in FACTS.plans:
        assert plan.label in told and plan.lucy_level not in told
    assert "devices can be signed in" not in told
    assert f"The person is on {FACTS.plan().label}." in told
    assert "never give a number of turns" in told and "never name the AI model" in told
    assert not re.search(r"\b\d+ (?:\w+ )?turns\b", told)
    assert chr(8212) not in told


def test_asked_what_she_can_do_the_plan_path_shows_an_answer_naming_only_what_she_can():
    """To-do T-20261201-28e6: eval case who-are-you ("what can you do?") once read out the
    can't-do list on a small model. The plan path now carries a worked answer, true for the
    person's settings, and the example never names download or Spotify."""
    told = cloud_prompt.plan_instructions(FACTS)
    assert "Asked what you can do" in told and "Name nothing you can't do." in told
    example = re.search(r'for example: "([^"]+)"', told).group(1)
    assert "mix" in example.lower()
    for never in ("download", "spotify", "can't", "cannot"):
        assert never not in example.lower(), never
    off = cloud_prompt.plan_instructions(replace(FACTS, proposals_on=False))
    shown = re.search(r'for example: "([^"]+)"', off).group(1)
    assert "make you a mix" not in shown and "find songs" in shown
    # the plain path's words are unchanged
    assert "Asked what you can do:" not in cloud_prompt.instructions(FACTS)


def test_the_plan_instructions_follow_the_persons_settings_and_the_allowance():
    off = cloud_prompt.plan_instructions(replace(FACTS, proposals_on=False))
    assert "proposals.new" not in off and "proposals are turned off" in off
    assert "search, narrow and count in the same plan" in off
    windows = cloud_prompt.plan_instructions(replace(FACTS, allowance=cloud_facts.WINDOWS))
    assert "five-hour session" in windows and "a share for each month" not in windows
    day = cloud_prompt.plan_instructions(replace(FACTS, month_reset_day=23))
    assert "comes back on the 23rd" in day
    no_rooms = cloud_prompt.plan_instructions(replace(FACTS, rooms_on=False))
    assert "- Rooms:" not in no_rooms and "open room" not in no_rooms


@pytest.mark.parametrize("build", [cloud_prompt.instructions, cloud_prompt.plan_instructions])
def test_both_paths_say_what_can_be_seen_from_the_same_generated_words(build):
    plain = cloud_cansee.for_account(FACTS)
    measured = cloud_cansee.for_account(FACTS, measured=True)
    assert plain.paragraph() in build(FACTS, plain)
    assert plain.paragraph() in build(FACTS)
    told = build(FACTS, measured)
    assert measured.paragraph() in told and plain.paragraph() not in told
    assert "Tempo (BPM), musical key and energy are measured for some songs" in told
    assert "Energy is not among what you can read here" not in told
    assert "Tempo (BPM), musical key and energy are not among what you can read" in build(FACTS)
