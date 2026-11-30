"""Plan catalogue v3 (PR #210 Phase 6): Plus and Pro, staged behind `billing.plans_v3`.

Contracts: v1 and v2 are untouched and stay current until the flag is on; v3 has the master
plan's numbers; each per-room switch matches its flag; an account still on an older version
keeps what v3 newly gates; Checkout never charges a version that is not released; Lucy's v2
allowance table is a proposal nothing meters against; the add-on and pass price setting parses
strictly; and the unit economics table is recomputed from the code.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from selecta import flags
from selecta.billing import offers, plans
from selecta.billing.plans import (
    FREE_1,
    FREE_2,
    FREE_3,
    PREMIUM_1,
    PREMIUM_2,
    PREMIUM_3,
    STANDARD_1,
    STANDARD_2,
    STANDARD_3,
)
from selecta.billing.stripe_sync import PricePlan
from selecta.usage import unit_economics


@pytest.fixture
def v3_on():
    flags.use("+billing.plans_v3")
    yield
    flags.use(None)


def test_v1_and_v2_are_untouched_by_v3():
    # the new fields default to what v1 and v2 always meant, so their values are as accepted
    assert FREE_2 == replace(FREE_1, version=2, library_soft_cap_songs=10_000)
    for plan in (FREE_1, FREE_2, STANDARD_1, STANDARD_2, PREMIUM_1, PREMIUM_2):
        assert plan.first_free_room is None
        assert plan.storage_from_addon is False
    room = PREMIUM_2.rooms
    assert (room.open_rooms, room.max_guests, room.max_hours) == (1, 100, 12)
    assert room.rooms_per_month is None
    assert all(getattr(room, feature) for feature in plans.ROOM_FEATURE_FLAGS)
    assert plans.CATALOGUE["premium"] == (PREMIUM_1, PREMIUM_2, PREMIUM_3)


def test_v2_stays_current_until_the_flag_is_on():
    assert plans.current_version() == 2
    assert plans.plan_for("standard") is STANDARD_2
    assert plans.plan_for(None) is FREE_2
    assert plans.plan_for("standard", 3) is STANDARD_3  # a v3 subscriber is v3 whatever the flag
    assert plans.plan_gated_flags() == plans.PREMIUM_ONLY
    assert plans.grandfathered_flags(PREMIUM_2) == frozenset()


def test_v3_becomes_current_with_the_flag(v3_on):
    assert plans.current_version() == 3
    assert plans.plan_for("standard") is STANDARD_3
    assert plans.plan_for(None) is FREE_3
    assert [p.label for p in plans.current_plans()] == ["Free", "Plus", "Pro"]
    assert plans.problems() == []
    assert plans.unlocking_plan("rooms") == "standard"
    assert plans.unlocking_plan("rooms.display") == "premium"


def test_v3_has_the_master_plans_numbers():
    plus, pro = STANDARD_3.rooms, PREMIUM_3.rooms
    assert (plus.rooms_per_month, plus.max_guests, plus.max_hours) == (2, 15, 4)
    assert (pro.rooms_per_month, pro.max_guests, pro.max_hours) == (None, 100, 12)
    assert not any(getattr(plus, feature) for feature in plans.ROOM_FEATURE_FLAGS)
    assert all(getattr(pro, feature) for feature in plans.ROOM_FEATURE_FLAGS)
    free_room = FREE_3.first_free_room
    assert FREE_3.rooms is None and (free_room.max_guests, free_room.max_hours) == (25, 4)
    for plan in (FREE_3, STANDARD_3, PREMIUM_3):
        assert plan.storage_bytes == plans.TRIAL_LOCKER_BYTES == 5 * plans.GB
        assert plan.exports_per_month == plans.TRIAL_LOCKER_EXPORTS == 3
        assert plan.storage_from_addon is True


def test_each_room_switch_matches_its_flag_from_v3_on():
    for plan in (STANDARD_3, PREMIUM_3):
        for feature, flag_id in plans.ROOM_FEATURE_FLAGS.items():
            assert plans.room_feature(plan, feature) == (flag_id in plan.flags)
    # Free's one free room has Plus's features: none of Pro's extras
    assert not any(plans.room_feature(FREE_3, f) for f in plans.ROOM_FEATURE_FLAGS)
    broken = replace(STANDARD_3, rooms=replace(STANDARD_3.rooms, tv_stage=True))
    assert any("tv_stage" in problem for problem in plans._plan_problems("standard", broken,
                                                                          flags.registry()))


def test_an_older_version_keeps_what_v3_newly_gates(v3_on):
    kept = plans.grandfathered_flags(PREMIUM_2)
    assert kept == {"rooms.vibe_pulse", "rooms.presets", "rooms.lucy_requests"}
    assert kept <= plans.entitled_flags("premium", 2)
    assert "rooms.vibe_pulse" not in plans.entitled_flags("standard", 3)
    assert plans.grandfathered_flags(PREMIUM_3) == frozenset()


def test_checkout_never_charges_a_version_not_released(v3_on):
    prices = {
        "price_v2": PricePlan("standard", 2, "month"),
        "price_v3": PricePlan("standard", 3, "month"),
        "price_v3y": PricePlan("standard", 3, "year"),
    }
    assert offers.checkout_price(prices, "standard", "month") == "price_v3"
    flags.use(None)
    assert offers.checkout_price(prices, "standard", "month") == "price_v2"
    assert offers.checkout_price(prices, "standard", "year") is None


def test_lucy_usage_2_is_a_proposal_nothing_meters_against():
    assert plans.LUCY_USAGE_2 not in plans.LUCY_USAGE
    assert plans.lucy_usage() is plans.LUCY_USAGE_1
    for plan_id, plan in plans.LUCY_USAGE_2.plans.items():
        assert plans._lucy_usage_plan_problems(plan_id, plan) == []
    assert set(plans.LUCY_USAGE_2.plans) == set(plans.CATALOGUE)


def test_offer_prices_parse_strictly_and_find_the_add_on_on_a_subscription():
    prices = offers.parse_offer_prices({
        "price_a": {"offer": "storage_100", "interval": "year"},
        "price_p": {"offer": "party_pass"},
    })
    assert offers.price_id_for("storage_100", "year", prices) == "price_a"
    assert offers.price_id_for("party_pass", None, prices) == "price_p"
    for bad in ({"price_x": {"offer": "storage_9"}}, {"nope": {"offer": "party_pass"}},
                {"price_y": {"offer": "storage_100", "interval": "week"}}):
        with pytest.raises(ValueError):
            offers.parse_offer_prices(bad)
    sub = {"id": "sub_1", "items": {"data": [
        {"id": "si_plan", "price": {"id": "price_plan"}},
        {"id": "si_add", "price": {"id": "price_a"}},
    ]}}
    held = offers.addon_in(sub, prices)
    assert held is not None and held.addon.id == "storage_100" and held.item_id == "si_add"
    assert held.interval == "year"
    assert offers.addon_in({"items": {"data": [{"price": "price_plan"}]}}, prices) is None


def test_add_ons_need_the_hosted_grant():
    states = flags.resolve("+billing.plans_v3 +billing.storage_addons -cloud.hosted_media")
    assert states["billing.storage_addons"].on is False
    assert states["billing.storage_addons"].why == "needs cloud.hosted_media"
    states = flags.resolve("+billing.plans_v3 +billing.storage_addons")
    assert states["billing.storage_addons"].on is True


def test_the_yearly_saving_comes_from_the_real_prices():
    assert offers.yearly_saving_pence(799, 6900) == 2688
    assert offers.yearly_saving_pence(499, 4900) == 1088
    assert offers.yearly_saving_pence(100, 1300) == 0


def test_the_unit_economics_table_is_recomputed_from_the_code():
    rows = {row["id"]: row for row in unit_economics.offer_margins()}
    print("\n" + unit_economics.margin_table())
    assert {"standard_month", "premium_year", "storage_500_year", "party_pass",
            "lucy_marathon"} <= set(rows)
    plus = rows["standard_month"]
    assert plus["price_gbp"] == 7.99
    assert plus["revenue_ex_vat_gbp"] == pytest.approx(7.99 / 1.2, abs=1e-3)
    # 1.5% + 20p, Billing 0.7% and Tax 0.5% on the price with VAT
    assert plus["fees_gbp"] == pytest.approx(7.99 * 0.027 + 0.20, abs=1e-3)
    # an add-on rides on the plan's invoice, so it pays no second 20p
    assert rows["storage_100_month"]["fees_gbp"] == pytest.approx(4.99 * 0.027, abs=1e-3)
    for row in rows.values():
        if row["typical_margin"] is not None:
            assert row["typical_margin"] >= row["worst_margin"]
    # the hybrid map's measured turn costs come from the registry's prices
    assert unit_economics.turn_usd("sonnet") == pytest.approx(0.010)
    assert unit_economics.lucy_month_usd("standard") == pytest.approx(3.125, abs=1e-3)
