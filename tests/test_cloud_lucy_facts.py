"""Lucy's product facts come from the code that owns each one (lucy/cloud_facts.py), and her
prompt's typed wording holds none of them (lucy/cloud_prompt.py).

Carol is on Free, Alice and Bob on Premium (`cloud_party`). No model is called: a scripted
provider stands in, and it records the instructions a turn was given.
"""

from __future__ import annotations

import re
from dataclasses import replace

import pytest
from cloud_party import ALICE, CAROL
from test_cloud_rooms_first_free import end_room, open_room
from test_lucy_cloud import converse, lucy, script, send  # noqa: F401

from selecta import flags
from selecta.billing import live_prices, plans, stripe_sync
from selecta.billing.live_prices import LivePrices, PriceList
from selecta.flags.matching import Rule, RuleKind
from selecta.flags.rules import RuleSnapshot
from selecta.lucy import cloud_agent, cloud_facts, cloud_prompt, cloud_tools
from selecta.lucy.cloud_facts import Facts
from selecta.lucy.providers import ScriptedProvider
from selecta.persistence import db_now, transaction
from selecta.usage import meters

pytest_plugins = ("cloud_party",)

DEFAULT = cloud_facts.defaults()


@pytest.fixture(autouse=True)
def _clean():
    yield
    live_prices.use(None)
    flags.use(None)


def said(**changed) -> str:
    return cloud_prompt.instructions(replace(DEFAULT, **changed))


def on_plan(plan_id: str, **changed) -> str:
    return said(plan_id=plan_id, **changed)


# Nothing that has an owner is typed into the prompt -----------------------------------------


def typed_facts(text: str) -> list[str]:
    """Every place `text` states something that has an owner elsewhere: a price, a device
    count, a plan name, a Lucy level name or the day an allowance comes back."""
    catalogue = [plans.plan_for(plan_id) for plan_id in plans.PLAN_IDS]
    names = {plan.label for plan in catalogue} | {meters.lucy_tier(plan) for plan in catalogue}
    names |= set(meters.LUCY_TIERS.values())
    patterns = [
        r"GBP\s*\d", r"£\s*\d", r"\b\d+\.\d\d\b",  # a price
        r"\b\d+\s+devices?\b", r"\b(?:one|two|three|four|five|six|ten)\s+plays?\b",  # devices
        r"\b\d+(?:st|nd|rd|th)\b", r"\bon the (?:first|1)\b",  # the day an allowance returns
        *(rf"\b{re.escape(name)}\b" for name in sorted(names, key=len, reverse=True)),
    ]
    return [found.group(0) for pattern in patterns for found in re.finditer(pattern, text)]


def test_the_check_itself_catches_each_kind_of_typed_fact():
    """What the prompt used to say by hand, sentence by sentence: each is caught."""
    assert typed_facts("Plans: Free, Standard (GBP 6.99 a month)") == [
        "GBP 6", "6.99", "Standard", "Free"]
    assert typed_facts("Standard costs £6.99") == ["£6", "6.99", "Standard"]
    assert typed_facts("Up to 10 devices can be signed in and one plays at a time") == [
        "10 devices", "one plays"]
    assert typed_facts("Rooms are part of Premium.") == ["Premium"]
    assert typed_facts('Lucy is "Lucy Basic" on a plan') == ["Lucy Basic"]
    assert typed_facts("comes back on the 1st") == ["1st"]
    assert typed_facts("their first room is free: one room, once") == []


def test_no_price_device_count_plan_name_or_reset_day_is_typed_into_the_prompt():
    assert typed_facts(cloud_prompt.STATIC_TEXT) == []
    # the static text really is the prompt's wording, not an empty string that passes anything
    assert "You are Lucy, the assistant inside SelectaDJ" in cloud_prompt.STATIC_TEXT
    assert "Rooms are part of {plan}" in cloud_prompt.STATIC_TEXT
    assert len(cloud_prompt.STATIC_TEXT) > 5_000
    # and every one of those facts is in what she is told, so they did come from the facts
    told = cloud_prompt.instructions(DEFAULT)
    assert {"GBP 6", "10 devices", "one plays", "1st", "Premium", "Lucy Basic"} <= set(
        typed_facts(told))


def test_the_prompt_is_the_same_words_for_the_same_facts():
    assert cloud_prompt.instructions(DEFAULT) == cloud_prompt.instructions(cloud_facts.defaults())
    assert cloud_prompt.INSTRUCTIONS == cloud_prompt.instructions(DEFAULT)
    assert cloud_prompt.PROMPT_VERSION == "cloud-lucy-9"
    assert "—" not in cloud_prompt.INSTRUCTIONS


# Each fact follows its owner ----------------------------------------------------------------


def test_plan_names_levels_and_prices_come_from_the_catalogue_and_the_price_list():
    told = cloud_prompt.INSTRUCTIONS
    assert ("Plans: Free, Standard (GBP 6.99 a month) and Premium (GBP 12.99 a month). "
            'Lucy is "Lucy Basic" on Free, "Lucy Standard" on Standard and "Lucy Advanced" on '
            "Premium; each higher plan gets more of Lucy. The person is on Free.") in told
    for plan in DEFAULT.plans:
        assert plan.label == plans.plan_for(plan.id).label
        assert plan.lucy_level == meters.lucy_tier(plans.plan_for(plan.id))
    assert [plan.id for plan in DEFAULT.plans] == ["free", "standard", "premium"]

    dearer = PriceList("stripe", {"free": {"month": 0, "year": 0},
                                  "standard": {"month": 799, "year": 6900},
                                  "premium": {"month": 1500, "year": 12000}})
    renamed = tuple(replace(plan, label="Plus", lucy_level="Lucy Plus") if plan.id == "standard"
                    else plan for plan in cloud_facts.plan_facts(dearer))
    told = said(plans=renamed, plan_id="standard")
    assert "Plans: Free, Plus (GBP 7.99 a month) and Premium (GBP 15 a month)." in told
    assert '"Lucy Plus" on Plus' in told and "The person is on Plus." in told
    assert "6.99" not in told and "Standard" not in told


def test_the_allowance_sentence_is_the_one_for_the_accounts_own_allowance():
    month = said(allowance=cloud_facts.MONTH)
    assert "a share for each month and comes back on the 1st; never give a number" in month
    assert "five-hour session" not in month
    windows = said(allowance=cloud_facts.WINDOWS)
    assert "a share for each five-hour session and a larger one for each week" in windows
    assert "each month" not in windows and "1st" not in windows
    assert windows == cloud_prompt.INSTRUCTIONS_WINDOWS
    # the day is the owner's, not the template's
    assert "comes back on the 15th;" in said(month_reset_day=15)
    assert "comes back on the 2nd;" in said(month_reset_day=2)
    assert DEFAULT.month_reset_day == 1


def test_device_counts_are_the_plans_own_and_go_when_devices_are_off():
    assert ("Up to 10 devices can be signed in and one plays at a time; any device can choose "
            "what plays.") in cloud_prompt.INSTRUCTIONS
    wider = tuple(replace(plan, devices_signed_in=5, devices_playing=2)
                  for plan in DEFAULT.plans)
    assert "Up to 5 devices can be signed in and two play at a time;" in said(plans=wider)
    solo = said(remote_control_on=False)
    assert "one plays at a time." in solo and "any device can choose" not in solo

    off = said(devices_on=False)
    assert "devices can be signed in" not in off and "Devices and the present" not in off
    assert 'The present: each message comes with a "Right now" block' in off
    assert "the names of their devices" not in off
    # the rest of the line about where music is kept stays
    assert "You can't tell which of the two a song is." in off


def test_rooms_name_the_plan_that_has_them_and_the_free_room_as_it_stands():
    free = cloud_prompt.INSTRUCTIONS
    assert "Rooms are part of Premium. The person's plan does not include them. You can't" in free
    assert "Rooms are part of Premium. The person's plan includes them." in on_plan("premium")
    for plan_id in ("free", "standard"):  # Standard has no Rooms either, so it is offered one
        told = on_plan(plan_id, first_room="available")
        assert ("The person's plan does not include them, but their first room is free: they "
                "can open one room, once, from the Rooms page, with no card.") in told
    assert "the room they have open now is their one free room" in said(first_room="in_use")
    used = said(first_room="used")
    assert "they have already had their one free room, so another room needs Premium." in used
    # a plan with Rooms is never told about a free one
    assert "free room" not in on_plan("premium", first_room="available")


def test_a_feature_switched_off_for_the_account_is_not_described():
    without_rooms = said(rooms_on=False)
    assert "Rooms" not in without_rooms and "open room" not in without_rooms
    assert "guests" not in without_rooms
    assert cloud_prompt.INSTRUCTIONS.count("\n- ") == without_rooms.count("\n- ") + 1

    quiet = said(proposals_on=False)
    assert "propose_" not in quiet and "Big changes need a yes" not in quiet
    assert "Save and play" not in quiet and "name them exactly (Play)" in quiet
    assert "proposals are turned off in the person's Lucy settings" in quiet
    assert "the person presses Play in the app;" in quiet
    assert "make the guess, and say it is a guess" in quiet


def test_what_she_cannot_read_follows_what_her_tools_return():
    told = cloud_prompt.INSTRUCTIONS
    assert "your tools return only a song's title, artist, album and length." in told
    assert "They return no genre, year or mood," in told
    assert "Tempo (BPM), musical key and energy are not among what your tools can read" in told
    assert "say you can't see tempo, key or energy from here" in told
    assert "song details (title, artist, album, length)" in told

    with_tempo = said(song_details=(*cloud_tools.SONG_DETAILS, "tempo", "genre"))
    assert "Musical key and energy are not among" not in with_tempo  # sentence case aside:
    assert "musical key and energy are not among what your tools can read" in with_tempo
    assert "say you can't see key or energy from here" in with_tempo
    assert "They return no year or mood," in with_tempo
    assert "(key, energy, slow, upbeat, calm)" in with_tempo

    measured = said(song_details=(*cloud_tools.SONG_DETAILS, "tempo", "key", "energy"))
    assert "not among what your tools can read" not in measured
    assert "You can't see the listening history" in measured


def test_the_song_details_she_is_told_are_the_ones_a_tool_returns():
    line = cloud_tools.song_line({"id": 7, "title": "T", "artist": "A", "album": "B",
                                  "duration_s": 200.0, "never": True})
    returned = {"length" if key == "min" else key for key in line} - {"id", "never_play"}
    assert returned == set(cloud_tools.SONG_DETAILS)
    assert DEFAULT.song_details == cloud_tools.SONG_DETAILS


def test_the_plan_change_note_names_the_level_from_the_catalogue():
    for plan_id in plans.PLAN_IDS:
        assert cloud_agent.tier_words(plan_id) == meters.lucy_tier(plans.plan_for(plan_id))
    assert cloud_agent.tier_words("no-such-plan") == "Lucy"


# Reading the facts for an account -----------------------------------------------------------


def facts_of(party, token: str, clock=None, **options) -> Facts:
    return cloud_facts.load(party.engine, party.workspaces[token], clock, **options)


def test_the_facts_are_read_for_the_accounts_own_plan(party):
    carol, alice = facts_of(party, CAROL), facts_of(party, ALICE)

    assert (carol.plan_id, alice.plan_id) == ("free", "premium")
    assert carol.plans == alice.plans == cloud_facts.plan_facts()
    assert carol.rooms_plan_id == "premium" and carol.rooms_on and alice.rooms_on
    assert carol.plan().rooms is False and alice.plan().rooms is True
    assert (carol.plan().devices_signed_in, carol.plan().devices_playing) == (
        plans.plan_for("free").devices_signed_in, plans.plan_for("free").devices_playing)
    assert carol.allowance == cloud_facts.MONTH and carol.month_reset_day == 1
    assert carol.devices_on and carol.remote_control_on and carol.proposals_on
    assert facts_of(party, CAROL, proposals_on=False).proposals_on is False
    # a clock is taken when one is given: this one is in the middle of a month
    assert facts_of(party, CAROL, lambda: 1_800_000_000.0).month_reset_day == 1


def test_the_free_room_is_said_as_it_stands_for_free_and_for_standard(party):
    assert facts_of(party, CAROL).first_room == "available"
    assert facts_of(party, ALICE).first_room is None  # Premium has Rooms

    opened = open_room(party)
    assert opened.status_code == 201, opened.text
    assert facts_of(party, CAROL).first_room == "in_use"
    end_room(party, opened.json()["room"]["id"])
    assert facts_of(party, CAROL).first_room == "used"

    with transaction(party.engine) as conn:
        stripe_sync.grant_override(
            conn, workspace_id=party.workspaces[CAROL], plan_id="standard",
            reason="facts test", actor="tests", expires_at=db_now(conn) + 86_400)
    standard = facts_of(party, CAROL)
    assert (standard.plan_id, standard.first_room) == ("standard", "used")


def test_standard_is_offered_the_free_room_too(party):
    with transaction(party.engine) as conn:
        stripe_sync.grant_override(
            conn, workspace_id=party.workspaces[CAROL], plan_id="standard",
            reason="facts test", actor="tests", expires_at=db_now(conn) + 86_400)
    found = facts_of(party, CAROL)
    assert (found.plan_id, found.first_room) == ("standard", "available")
    assert "their first room is free" in cloud_prompt.instructions(found)


def test_flags_decide_what_is_on_as_they_do_for_the_accounts_pages(party):
    flags.use("-rooms.first_free")
    assert facts_of(party, CAROL).first_room is None
    flags.use("-rooms")
    off = facts_of(party, CAROL)
    assert off.rooms_on is False and off.first_room is None
    flags.use("-devices.remote_control")
    assert facts_of(party, CAROL).remote_control_on is False
    flags.use("")

    # a staff rule that switches Rooms off for one workspace reaches only that workspace
    rule = Rule(RuleKind.WORKSPACES, {"ids": [party.workspaces[CAROL]], "on": False})
    rules = RuleSnapshot(1, {"rooms": (rule,)})
    assert facts_of(party, CAROL, rules=rules).rooms_on is False
    assert facts_of(party, ALICE, rules=rules).rooms_on is True


def test_the_prices_are_the_live_ones(party):
    dearer = PriceList("stripe", {"free": {"month": 0, "year": 0},
                                  "standard": {"month": 799, "year": 6900},
                                  "premium": {"month": 1500, "year": 12000}})
    found = facts_of(party, CAROL, prices=dearer)
    assert found.prices_source == "stripe"
    assert (found.plan("standard").month_pence, found.plan("premium").year_pence) == (799, 12000)
    assert facts_of(party, CAROL).prices_source == "catalogue"


# A turn is told them ------------------------------------------------------------------------


class Recording(ScriptedProvider):
    def __init__(self, steps):
        super().__init__(steps)
        self.systems: list[list[str]] = []

    async def turn(self, system, messages, tools, on_text):
        self.systems.append(list(system))
        return await super().turn(system, messages, tools, on_text)


class FixedPrices:
    """Stripe's answer for the four prices, as `HttpStripeClient._get` gives it."""

    AMOUNTS = {"price_sm": (799, "month"), "price_sy": (6900, "year"),
               "price_pm": (1500, "month"), "price_py": (12000, "year")}
    MAP = ('{"price_sm":{"plan":"standard","interval":"month"},'
           '"price_sy":{"plan":"standard","interval":"year"},'
           '"price_pm":{"plan":"premium","interval":"month"},'
           '"price_py":{"plan":"premium","interval":"year"}}')

    def _get(self, path, params):
        amount, interval = self.AMOUNTS[path.rsplit("/", 1)[-1]]
        return {"active": True, "currency": "gbp", "unit_amount": amount,
                "tax_behavior": "inclusive", "recurring": {"interval": interval,
                                                           "interval_count": 1}}


def test_a_turn_is_told_this_accounts_facts_and_stripes_prices(lucy, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SELECTA_STRIPE_PRICES", FixedPrices.MAP)
    live_prices.use(LivePrices(client=FixedPrices, background=False))
    provider = Recording([{"chunks": ["Hello."]}])
    lucy.extra["script"]["provider"] = provider

    conversation = converse(lucy, CAROL)
    assert send(lucy, CAROL, conversation, "what plans are there?").status_code == 200

    told = provider.systems[0][0]
    assert "Plans: Free, Standard (GBP 7.99 a month) and Premium (GBP 15 a month)." in told
    assert "The person is on Free." in told
    assert "their first room is free" in told
    assert "a share for each month and comes back on the 1st" in told
    assert typed_facts(cloud_prompt.STATIC_TEXT) == []


def test_with_live_prices_off_a_turn_is_told_the_built_in_prices(lucy, monkeypatch):  # noqa: F811
    flags.use("+cloud.local_media +lucy.cloud_conversation -billing.live_prices")
    monkeypatch.setenv("SELECTA_STRIPE_PRICES", FixedPrices.MAP)
    live_prices.use(LivePrices(client=FixedPrices, background=False))
    provider = Recording([{"chunks": ["Hello."]}])
    lucy.extra["script"]["provider"] = provider

    conversation = converse(lucy, ALICE)
    assert send(lucy, ALICE, conversation, "what plans are there?").status_code == 200

    told = provider.systems[0][0]
    assert "Standard (GBP 6.99 a month) and Premium (GBP 12.99 a month)" in told
    assert "The person is on Premium." in told and "The person's plan includes them." in told
