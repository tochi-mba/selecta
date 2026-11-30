"""Room quotas and caps by plan, and the Party Night Pass (plan catalogue v3, PR #210 Phase 6).

With `billing.plans_v3` on: Plus opens two Hangout Rooms a calendar month at 15 guests and 4
hours, and the third is refused in words that name what opens more; Pro has no monthly limit;
Free's one free room runs on Free's own terms. A Party Night Pass opens one room on Pro's terms
within 24 hours, and a room it opened runs on after the pass's 24 hours end. With the flag off,
none of this is said and v2 rooms are exactly as before.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from cloud_party import CAROL, auth

from selecta import flags
from selecta.billing import party_pass, plans, stripe_sync
from selecta.billing.schema import party_passes
from selecta.persistence import db_now, transaction
from selecta.rooms import tiers
from selecta.rooms.schema import rooms

pytest_plugins = ("cloud_party",)


@pytest.fixture
def v3():
    flags.use("+billing.plans_v3 +billing.party_pass")
    yield
    flags.use(None)


def on_plan(party, plan_id: str, token: str = CAROL) -> None:
    with transaction(party.engine) as conn:
        stripe_sync.grant_override(
            conn, workspace_id=party.workspaces[token], plan_id=plan_id,
            reason="room tier test", actor="tests", expires_at=db_now(conn) + 86_400,
        )


def open_room(party, token: str = CAROL):
    return party.client.post("/api/rooms", headers=auth(token), json={"name": "Hangout"})


def end_room(party, room_id: str, token: str = CAROL) -> None:
    answer = party.client.post(f"/api/rooms/{room_id}/end", headers=auth(token))
    assert answer.status_code == 200, answer.text


def current(party, token: str = CAROL) -> dict:
    answer = party.client.get("/api/rooms/current", headers=auth(token))
    assert answer.status_code == 200, answer.text
    return answer.json()


def give_pass(party, token: str = CAROL, *, age_seconds: float = 0.0) -> None:
    with transaction(party.engine) as conn:
        now = db_now(conn) - age_seconds
        assert party_pass.credit(conn, workspace_id=party.workspaces[token],
                                 payment_id=f"pi_{token}_{age_seconds}", now=now)


def test_plus_opens_two_hangout_rooms_a_month_then_hears_what_opens_more(v3, party):
    on_plan(party, "standard")
    for _ in range(2):
        opened = open_room(party)
        assert opened.status_code == 201, opened.text
        settings = opened.json()["room"]["settings"]
        assert (settings["max_guests"], settings["max_hours"]) == (15, 4)
        end_room(party, opened.json()["room"]["id"])
    tier = current(party)["tier"]
    assert (tier["plan_label"], tier["rooms_per_month"], tier["opened_this_month"]) == (
        "Plus", 2, 2)
    assert tier["features"]["tv_stage"] is False
    third = open_room(party)
    assert third.status_code == 403
    detail = third.json()["detail"]
    assert detail["code"] == "monthly_rooms_used" and detail["plan"] == "premium"
    assert "Pro has no monthly limit" in detail["message"]
    assert "Party Night Pass" in detail["message"]


def test_pro_has_no_monthly_limit(v3, party):
    on_plan(party, "premium")
    for _ in range(3):
        opened = open_room(party)
        assert opened.status_code == 201, opened.text
        assert opened.json()["room"]["settings"]["max_guests"] == 100
        end_room(party, opened.json()["room"]["id"])
    assert current(party)["tier"]["rooms_per_month"] is None


def test_a_running_room_is_never_cut_off_by_the_monthly_count(v3, party):
    on_plan(party, "standard")
    first = open_room(party).json()["room"]["id"]
    end_room(party, first)
    second = open_room(party)
    assert second.status_code == 201
    room_id = second.json()["room"]["id"]
    # the month's rooms are used while this one is on: it stays open, with its own limits
    told = current(party)
    assert told["room"]["room"]["id"] == room_id
    assert told["room"]["room"]["status"] == "open"
    assert told["tier"]["opened_this_month"] == 2


def test_free_keeps_its_one_free_room_on_its_own_terms(v3, party):
    free = current(party)["first_free"]
    assert (free["state"], free["max_guests"], free["max_hours"]) == ("available", 25, 4)
    assert free["plan_label"] == "Plus"


def test_a_pass_opens_one_pro_room_and_its_room_outlives_the_pass(v3, party):
    give_pass(party)
    opened = open_room(party)
    assert opened.status_code == 201, opened.text
    assert opened.json()["room"]["settings"]["max_guests"] == 100
    room_id = opened.json()["room"]["id"]
    workspace = party.workspaces[CAROL]
    with transaction(party.engine) as conn:
        # the pass's 24 hours end while the room is on
        conn.execute(sa.update(party_passes).values(expires_at=db_now(conn) - 1))
        now = db_now(conn)
        assert party_pass.look(conn, workspace, now).state == party_pass.IN_USE
        assert "rooms.display" in tiers.pass_flags(conn, workspace, plans.plan_for("free"), now)
        # a pass room is not one of the plan's monthly rooms, nor the free room
        assert tiers.opened_this_month(conn, workspace, now) == 0
    told = current(party)
    assert told["room"]["room"]["id"] == room_id and told["room"]["room"]["status"] == "open"


def test_a_pass_expires_after_24_hours_unused(v3, party):
    on_plan(party, "standard")
    give_pass(party, age_seconds=party_pass.LIFETIME_SECONDS + 60)
    workspace = party.workspaces[CAROL]
    with transaction(party.engine) as conn:
        now = db_now(conn)
        found = party_pass.look(conn, workspace, now)
        assert found is not None and found.state == party_pass.EXPIRED
        plan = plans.plan_for("standard")
        assert tiers.entitlement(conn, workspace, plan, now).party_pass is False
        assert tiers.pass_flags(conn, workspace, plan, now) == frozenset()
        assert party_pass.claim(conn, workspace, "room-x", now) is False
    # still a live pass within its 24 hours
    give_pass(party, age_seconds=party_pass.LIFETIME_SECONDS - 600)
    with transaction(party.engine) as conn:
        now = db_now(conn)
        assert party_pass.look(conn, workspace, now).state == party_pass.READY
        assert tiers.entitlement(conn, workspace, plans.plan_for("standard"), now).party_pass


def test_with_the_flag_off_v2_rooms_are_as_before(party):
    on_plan(party, "standard")
    assert "tier" not in current(party)
    with transaction(party.engine) as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(rooms)).scalar_one() == 0
