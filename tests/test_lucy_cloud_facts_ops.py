"""`plans.list` and `account.me`: product facts as two read operations of Cloud Lucy's bundle
(`cloud_facts_ops`, ADR-0490 task 6). Plans are written by hand, so no model is called.

Carol is on Free, Alice on Premium (`cloud_party`).
"""

from __future__ import annotations

import json
from dataclasses import replace

from cloud_party import ALICE, CAROL
from test_lucy_cloud_ops import cloud, run, step, turn  # noqa: F401  (cloud is a fixture)

from selecta.billing import live_prices
from selecta.lucy import cloud_facts, cloud_facts_ops, cloud_jobs, cloud_ops, cloud_weft

pytest_plugins = ("cloud_party",)

FACTS_OPS = ("plans.list", "account.me")
TURN_TOOL_BUDGET = 13_500
"""The most characters (the loose dialect's description and schema together) the tool of any
one turn may have, since every word of it goes out on every turn. Measured on 6 Dec 2026: 13,213
on the Rooms page, the largest, with page jobs, memory and the one-click actions on (all on by
default) in the default trimmed set, and 11,407 on no page. The budget was 11,000 for the whole
bundle, set when the whole bundle was 6,072 (4cab7932). Since 7953ea18 a turn is offered only
its own page's operations, so the whole bundle (16,798) is no tool a turn is sent; the one-click
actions then added 4,537 characters (2753568b) and the transition operations 2,040 (b6ec6cb3).
Their words were trimmed by 675 a turn to fit; naming the measured song fields in tracks.search
then added 79, and mix.steer's `minutes` 74 (13,366 on the Rooms page). Growing past this is a
decision: trim first."""


def changed_prices() -> live_prices.PriceList:
    """A price list no file has: a price that shows up in an answer can only have come from it."""
    amounts = {plan: dict(prices) for plan, prices in live_prices.CATALOGUE.items()}
    amounts["standard"]["month"] = 777
    amounts["standard"]["year"] = 7300
    return live_prices.PriceList("stripe", amounts)


def facts_for(party, token: str, **changes) -> cloud_facts.Facts:
    found = cloud_facts.load(party.engine, party.workspaces[token], prices=changed_prices())
    return replace(found, **changes) if changes else found


def test_plans_list_gives_every_plan_with_the_live_prices(cloud):  # noqa: F811
    one = turn(cloud, CAROL)
    one.data.facts = facts = facts_for(cloud, CAROL)
    result = run(one, [{"id": "p", "op": "plans.list", "input": {}}])
    assert result["ok"], result["text"]
    rows = step(result, "p")["items"]
    assert [row.name for row in rows] == [plan.label for plan in facts.plans]
    standard = next(row for row in rows if row.name == facts.plan("standard").label)
    assert (standard.monthly, standard.yearly) == ("GBP 7.77 a month", "GBP 73 a year")
    assert "GBP 7.77 a month or GBP 73 a year" in result["text"]
    assert "6.99" not in result["text"]  # the built-in price is not what the live list says
    free = next(row for row in rows if row.yours)
    assert free.name == facts.plan().label and free.monthly == cloud_facts_ops.FREE
    assert f"{free.name} (their plan): free" in result["text"]
    for row, plan in zip(rows, facts.plans, strict=True):
        assert (row.lucy, row.devices, row.playing) == (
            plan.lucy_level, plan.devices_signed_in, plan.devices_playing)
        assert (row.rooms == cloud_facts_ops.ROOMS_INCLUDED) is plan.rooms


def test_account_me_is_this_account_and_nobody_elses(cloud):  # noqa: F811
    one = turn(cloud, CAROL)
    one.data.facts = facts = facts_for(cloud, CAROL)
    mine = step(run(one, [{"id": "me", "op": "account.me", "input": {}}]), "me")["data"]
    assert mine == cloud_facts_ops.account(facts)
    assert mine["plan"] == facts.plan().label and mine["lucy"] == facts.plan().lucy_level
    assert mine["allowance"].startswith("a share for each month; it comes back on the ")
    assert "proposals" in mine["on"]

    other = turn(cloud, ALICE)
    other.data.facts = premium = facts_for(cloud, ALICE)
    theirs = step(run(other, [{"id": "me", "op": "account.me", "input": {}}]), "me")["data"]
    assert theirs["plan"] == premium.plan().label != mine["plan"]
    assert theirs["rooms"] == cloud_facts_ops.ROOMS_INCLUDED


def test_account_me_follows_the_allowance_the_free_room_and_what_is_switched_off(cloud):  # noqa: F811
    facts = facts_for(cloud, CAROL)
    windows = cloud_facts_ops.account(replace(facts, allowance=cloud_facts.WINDOWS))
    assert "five-hour session" in windows["allowance"] and "week" in windows["allowance"]
    monthly = cloud_facts_ops.account(replace(facts, month_reset_day=22))
    assert monthly["allowance"].endswith("comes back on the 22nd")
    for words in (windows["allowance"], monthly["allowance"]):
        assert "turn" not in words and "token" not in words  # never a count (ADR-0484 rule 4)
    for state, words in cloud_facts_ops.FIRST_ROOM.items():
        assert cloud_facts_ops.account(replace(facts, first_room=state))["rooms"] == words
    assert (cloud_facts_ops.account(replace(facts, first_room=None))["rooms"]
            == cloud_facts_ops.ROOMS_NOT_INCLUDED)
    off = cloud_facts_ops.account(replace(facts, rooms_on=False, devices_on=False,
                                          remote_control_on=False, proposals_on=False))
    assert off["rooms"] == cloud_facts_ops.ROOMS_OFF and off["on"] == []


def test_a_turn_with_no_facts_is_told_so_and_nothing_is_made_up(cloud):  # noqa: F811
    one = turn(cloud, CAROL)
    assert one.data.facts is None
    result = run(one, [{"id": "p", "op": "plans.list", "input": {}},
                       {"id": "me", "op": "account.me", "input": {}}])
    assert not result["ok"]
    assert step(result, "p")["error"] == cloud_facts_ops.NO_FACTS
    assert step(result, "me")["error"] == cloud_facts_ops.NO_FACTS


def test_both_are_reads_with_card_words_and_stay_when_proposals_are_off(cloud):  # noqa: F811
    bundle = cloud_ops.bundle()
    assert bundle.title_of("plans.list") == "Looking at the plans"
    assert bundle.title_of("account.me") == "Looking at your account"
    for name in FACTS_OPS:
        assert bundle.tier_of(name) == "read" and bundle.family_of(name) == "other"
    one = turn(cloud, CAROL)
    one.data.facts = facts_for(cloud, CAROL)
    result = run(one, [{"id": "p", "op": "plans.list", "input": {}},
                       {"id": "me", "op": "account.me", "input": {}}], proposals_on=False)
    assert result["ok"], result["text"]
    include, variant = cloud_ops.include_for(proposals_on=False)
    described = bundle.bound(include=include, variant=variant).description
    assert all(f"- {name} " in described for name in FACTS_OPS)


def size(bound) -> int:
    return len(bound.description) + len(json.dumps(bound.schema))


def largest_turn_tool() -> tuple[int, str]:
    """The size of the largest tool one turn is sent, and its page: every page, with every
    default on, in the default operation set."""
    sizes = []
    for page in ("", *cloud_jobs.slices(True)):
        bound = cloud_weft.binding(proposals_on=True, dialect="loose", ops=cloud_weft.OPS[0],
                                   slice=page, jobs=True, memory=True, actions=True).text
        sizes.append((size(bound), page or "no"))
    return max(sizes)


def test_the_two_operations_stay_small_in_the_loose_dialect():
    """Every word of a turn's one tool is sent on every turn, so the facts operations are held
    to a budget, and so is the largest tool a turn is sent: measured in characters of the loose
    dialect's description and schema together."""
    bundle = cloud_ops.bundle()
    everything = bundle.bound(dialect="loose")
    without = bundle.bound(include=lambda op: op.name not in FACTS_OPS, variant="no-facts",
                           dialect="loose")
    assert 0 < size(everything) - size(without) <= 400
    measured, page = largest_turn_tool()
    assert measured <= TURN_TOOL_BUDGET, f"the {page} page's tool is {measured} characters"


def test_no_price_plan_name_or_count_is_typed_into_the_operations():
    typed = " ".join([
        *(op.description for op in cloud_ops.bundle().operations if op.name in FACTS_OPS),
        cloud_facts_ops.Plans.description or "", cloud_facts_ops.NO_FACTS,
        cloud_facts_ops.ROOMS_FIRST_FREE, cloud_facts_ops.ROOMS_OFF,
        *cloud_facts_ops.FIRST_ROOM.values(),
    ])
    assert "GBP" not in typed and chr(8212) not in typed
    for plan in cloud_facts.defaults().plans:
        assert plan.label not in typed and plan.lucy_level not in typed
    assert not any(character.isdigit() for character in typed)
