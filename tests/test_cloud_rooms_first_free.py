"""The first room is on us (flag `rooms.first_free`, to-do T-20261126-528f).

A workspace whose plan has no Rooms may open one room free, on the terms of the plan that has
them, once. These tests hold the server to that: what the account and the room page are told,
that the room is spent when it opens and stays spent (closed early, its row gone, the workspace
made again, another workspace of the same person, an alias of the same email), what a plan
change in the middle does, and that with the flag off nothing here exists.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from cloud_party import ALICE, CAROL, auth
from test_cloud_rooms_fakes import PEPPER

from selecta import flags
from selecta.authz.schema import audit_events
from selecta.billing import plans, stripe_sync
from selecta.flags import rules as flag_rules
from selecta.flags.matching import Rule, RuleKind
from selecta.identity import accounts
from selecta.identity.deletion_effects import PRESERVED_WORKSPACE_TABLES, AccountDeletionEffects
from selecta.identity.schema import users, workspace_members, workspaces
from selecta.identity.tokens import Claims
from selecta.persistence import db_now, metadata, new_id, transaction
from selecta.persistence.registry import load_all_tables
from selecta.rooms import first_free
from selecta.rooms.errors import Refusal, RoomError
from selecta.rooms.schema import room_free_grants, room_free_spent, rooms
from selecta.work.schema import outbox_events

pytest_plugins = ("cloud_party",)

USED_WORDS = "You've hosted your free room. Rooms are part of Premium."
PREMIUM = plans.plan_for("premium").rooms


def account(party, token: str = CAROL) -> dict:
    answer = party.client.get("/api/account", headers=auth(token))
    assert answer.status_code == 200, answer.text
    return answer.json()


def current(party, token: str = CAROL) -> dict:
    answer = party.client.get("/api/rooms/current", headers=auth(token))
    assert answer.status_code == 200, answer.text
    return answer.json()


def open_room(party, token: str = CAROL, name: str = "First party"):
    return party.client.post("/api/rooms", headers=auth(token), json={"name": name})


def end_room(party, room_id: str, token: str = CAROL) -> None:
    answer = party.client.post(f"/api/rooms/{room_id}/end", headers=auth(token))
    assert answer.status_code == 200, answer.text


def host_one(party, token: str = CAROL) -> str:
    """Open the free room and close it straight away. Returns its id."""
    opened = open_room(party, token)
    assert opened.status_code == 201, opened.text
    room_id = opened.json()["room"]["id"]
    end_room(party, room_id, token)
    return room_id


def long_ago(party, room_id: str) -> None:
    """The room ended more than a day ago, so its host no longer keeps the room page."""
    with transaction(party.engine) as conn:
        then = db_now(conn) - first_free.AFTERGLOW_SECONDS - 60
        conn.execute(sa.update(rooms).where(rooms.c.id == room_id).values(ended_at=then))


def count(party, table) -> int:
    with transaction(party.engine) as conn:
        return conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()


def premium(party, token: str) -> str:
    """Put a workspace on Premium by a staff override. Returns the override's id."""
    with transaction(party.engine) as conn:
        return stripe_sync.grant_override(
            conn,
            workspace_id=party.workspaces[token],
            plan_id="premium",
            reason="first free room test",
            actor="tests",
            expires_at=db_now(conn) + 86_400,
        )


def back_to_free(party, override_id: str) -> None:
    with transaction(party.engine) as conn:
        assert stripe_sync.revoke_override(conn, override_id, "tests")


def new_person(party, email: str):
    """Someone else signed up, with a personal workspace of their own."""
    claims = Claims(
        subject=f"user_{new_id()}",
        issued_at=1_000,
        expires_at=4_000_000_000,
        email=email,
        email_verified=True,
    )
    with transaction(party.engine) as conn:
        return accounts.provision(conn, claims, age_confirmed=True)


# What the account and the room page are told ----------------------------------------------


def test_a_plan_without_rooms_is_offered_its_first_room_free(party):
    told = account(party)

    assert told["entitlement"]["plan"] == "free"
    assert told["rooms"] == {"first_free": "available", "plan": "premium"}
    # until it is used the account has Rooms, with everything a room does together
    assert told["features"]["rooms"] is True
    assert told["features"]["rooms.votes"] is True
    assert told["features"]["rooms.recap"] is True
    assert "rooms" not in told["feature_locks"]
    # nothing else Premium has comes with it
    assert told["features"]["lucy.deep_plan"] is False
    assert current(party) == {
        "room": None,
        "first_free": {
            "state": "available",
            "plan": "premium",
            "plan_label": "Premium",
            "max_guests": PREMIUM.max_guests,
            "max_hours": PREMIUM.max_hours,
        },
    }


def test_a_plan_with_rooms_hears_nothing_about_a_free_one(party):
    assert account(party, ALICE)["rooms"] == {"first_free": None}
    assert current(party, ALICE) == {"room": None}
    opened = party.open_room(ALICE)
    assert opened["first_free"] is False
    assert count(party, room_free_grants) == 0


def test_the_free_room_runs_on_the_rooms_plans_terms_and_is_spent_as_it_opens(party):
    opened = open_room(party)

    assert opened.status_code == 201, opened.text
    room = opened.json()
    assert room["first_free"] is True
    settings = room["room"]["settings"]
    assert settings["max_guests"] == PREMIUM.max_guests
    assert settings["max_hours"] == PREMIUM.max_hours
    assert settings["renders_per_hour"] == PREMIUM.request_renders_per_hour
    assert account(party)["rooms"]["first_free"] == "in_use"
    assert current(party)["first_free"]["state"] == "in_use"
    with transaction(party.engine) as conn:
        grant = conn.execute(sa.select(room_free_grants)).mappings().one()
        claimed = conn.execute(
            sa.select(audit_events.c.resource_id, audit_events.c.workspace_id).where(
                audit_events.c.action == first_free.CLAIMED
            )
        ).all()
        said = conn.execute(
            sa.select(outbox_events.c.payload).where(outbox_events.c.topic == first_free.EVENT)
        ).scalars().all()
    assert grant["workspace_id"] == party.workspaces[CAROL]
    assert grant["room_id"] == room["room"]["id"]
    # the email is kept only as a keyed hash
    assert grant["owner_key"] == first_free.owner_key("carol@example.test", PEPPER)
    assert "carol" not in grant["owner_key"]
    assert claimed == [(room["room"]["id"], party.workspaces[CAROL])]
    # the host's open pages are told to read the account again
    assert said == [{"state": "in_use", "room_id": room["room"]["id"]}]


def test_a_second_press_opens_no_second_room(party):
    first = open_room(party)
    again = open_room(party, name="Second press")

    assert first.status_code == 201
    assert again.status_code == 409
    assert again.json()["detail"] == {
        "code": "already_open", "message": "Your free room is already open.",
    }
    assert count(party, rooms) == 1
    assert count(party, room_free_grants) == 1


def test_the_claim_decides_even_when_two_requests_both_read_available(party):
    """Two presses that both read "available" before either wrote: the second finds the room
    the first one made and opens nothing."""
    service = party.app.state.rooms
    stale = service.plans.rooms_entitlement(party.workspaces[CAROL])
    assert stale.first_free is True
    assert open_room(party).status_code == 201
    service.plans.rooms_entitlement = lambda _workspace: stale

    with pytest.raises(RoomError) as refused:
        service.open_room(party.workspaces[CAROL], "Raced")

    assert refused.value.refusal is Refusal.ALREADY_OPEN
    assert refused.value.message == first_free.OPEN_WORDS
    assert count(party, rooms) == 1
    assert count(party, room_free_grants) == 1


def test_a_stale_read_after_the_room_ended_is_refused_by_the_claim(party):
    service = party.app.state.rooms
    stale = service.plans.rooms_entitlement(party.workspaces[CAROL])
    host_one(party)
    service.plans.rooms_entitlement = lambda _workspace: stale

    with pytest.raises(RoomError) as refused:
        service.open_room(party.workspaces[CAROL], "Raced")

    assert refused.value.refusal is Refusal.FREE_ROOM_USED
    assert count(party, rooms) == 1


def test_a_room_that_fails_to_open_spends_nothing(party, monkeypatch):
    from selecta.rooms import lifecycle

    monkeypatch.setattr(lifecycle, "passes_unique", lambda _conn, _statement: False)
    with pytest.raises(RuntimeError):
        party.app.state.rooms.open_room(party.workspaces[CAROL], "Unlucky")
    monkeypatch.undo()

    assert count(party, room_free_grants) == 0
    assert account(party)["rooms"]["first_free"] == "available"
    assert open_room(party).status_code == 201


# It stays spent ----------------------------------------------------------------------------


def test_closing_it_early_keeps_it_spent(party):
    room_id = host_one(party)

    told = account(party)
    assert told["rooms"] == {"first_free": "used", "plan": "premium"}
    # for a day the host keeps the room page, to read how the night went
    assert told["features"]["rooms"] is True
    assert told["features"]["rooms.recap"] is True
    assert current(party)["first_free"]["state"] == "used"
    refused = open_room(party, name="Another")
    assert refused.status_code == 403
    assert refused.json()["detail"] == {
        "code": "free_room_used", "message": USED_WORDS, "flag": "rooms", "plan": "premium",
    }
    with transaction(party.engine) as conn:
        said = conn.execute(
            sa.select(outbox_events.c.payload)
            .where(outbox_events.c.topic == first_free.EVENT)
            .order_by(outbox_events.c.seq)
        ).scalars().all()
    assert [event["state"] for event in said] == ["in_use", "used"]
    assert party.client.get(f"/api/rooms/{room_id}/recap", headers=auth(CAROL)).status_code == 200


def test_a_day_later_rooms_are_the_locked_teaser_again_and_say_why(party):
    long_ago(party, host_one(party))

    told = account(party)
    assert told["features"]["rooms"] is False
    assert told["features"]["rooms.votes"] is False
    assert told["feature_locks"]["rooms"] == "premium"
    assert told["rooms"] == {"first_free": "used", "plan": "premium"}
    assert current(party)["first_free"]["state"] == "used"
    refused = open_room(party, name="Another")
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "free_room_used"
    assert refused.json()["detail"]["message"] == USED_WORDS
    assert refused.json()["detail"]["plan"] == "premium"


def test_it_stays_spent_when_the_rooms_own_row_is_gone(party):
    room_id = host_one(party)
    with transaction(party.engine) as conn:
        conn.execute(sa.delete(rooms).where(rooms.c.id == room_id))

    assert account(party)["rooms"]["first_free"] == "used"
    assert account(party)["features"]["rooms"] is False
    assert open_room(party).json()["detail"]["code"] == "free_room_used"


def test_the_workspace_deleted_and_made_again_is_still_spent(party):
    """The same person with a new personal workspace (the repair that makes one when theirs is
    missing) has still had their free room."""
    old = party.workspaces[CAROL]
    host_one(party)
    with transaction(party.engine) as conn:
        owner = conn.execute(
            sa.select(workspaces.c.owner_user_id).where(workspaces.c.id == old)
        ).scalar_one()
        conn.execute(sa.delete(rooms).where(rooms.c.workspace_id == old))
        conn.execute(sa.delete(workspace_members).where(workspace_members.c.workspace_id == old))
        conn.execute(sa.delete(workspaces).where(workspaces.c.id == old))
    with transaction(party.engine) as conn:
        assert accounts.personal_workspace(conn, owner) is None
    # finishing sign-up again makes the personal workspace afresh
    made = party.client.post(
        "/api/onboarding/complete", headers=auth(CAROL), json={"age_confirmed": True}
    )
    assert made.status_code == 201, made.text
    told = account(party)
    fresh = told["workspace"]["id"]
    assert fresh != old
    # the new workspace has no row of its own yet, so it is invited; the claim knows better
    assert told["rooms"]["first_free"] == "available"

    refused = open_room(party)

    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "free_room_used"
    assert count(party, rooms) == 0
    # and from then on it is told so, not invited again
    assert account(party)["rooms"]["first_free"] == "used"
    assert current(party)["first_free"]["state"] == "used"


def test_another_workspace_of_the_same_person_does_not_get_one(party):
    host_one(party)
    second = new_id()
    with transaction(party.engine) as conn:
        owner = conn.execute(
            sa.select(workspaces.c.owner_user_id).where(workspaces.c.id == party.workspaces[CAROL])
        ).scalar_one()
        now = db_now(conn)
        conn.execute(
            workspaces.insert().values(
                id=second, name="Second", kind="team", owner_user_id=owner, created_at=now
            )
        )

    with pytest.raises(RoomError) as refused:
        party.app.state.rooms.open_room(second, "Again")

    assert refused.value.refusal is Refusal.FREE_ROOM_USED
    with transaction(party.engine, second) as conn:
        assert first_free.look(conn, second).state == first_free.USED
    assert count(party, rooms) == 1


def test_an_alias_of_the_same_mailbox_is_the_same_host(party):
    host_one(party)
    alias = new_person(party, "Carol+party@Example.test")

    with pytest.raises(RoomError) as refused:
        party.app.state.rooms.open_room(alias.workspace.id, "Alias party")

    assert refused.value.refusal is Refusal.FREE_ROOM_USED
    with transaction(party.engine, alias.workspace.id) as conn:
        assert first_free.look(conn, alias.workspace.id).state == first_free.USED
    # someone with a mailbox of their own is a new host
    other = new_person(party, "dana@example.test")
    assert party.app.state.rooms.open_room(other.workspace.id, "Dana's").room.live


def erase(party, workspace_id: str) -> None:
    """What account erasure removes for a workspace, chosen exactly as its sweep chooses
    (`AccountDeletionEffects.delete_workspace_rows`): every table with a workspace, bar the few
    it keeps."""
    load_all_tables()
    with transaction(party.engine, workspace_id) as conn:
        for table in reversed(metadata.sorted_tables):
            if "workspace_id" not in table.c or table.name in PRESERVED_WORKSPACE_TABLES:
                continue
            conn.execute(table.delete().where(table.c.workspace_id == workspace_id))


def test_an_erased_account_leaves_nothing_about_its_free_room_by_default(party):
    carol = account(party)["user"]["id"]
    host_one(party)
    erase(party, party.workspaces[CAROL])

    assert count(party, room_free_grants) == 0
    assert count(party, room_free_spent) == 0
    with transaction(party.engine) as conn:
        left = AccountDeletionEffects._remaining_user_references(conn, carol)
    assert not [name for name in left if name.startswith("room_free")]
    back = new_person(party, "carol@example.test")
    assert party.app.state.rooms.open_room(back.workspace.id, "Back again").room.live


def test_with_the_memory_on_an_erased_accounts_email_has_still_had_its_room(party):
    flags.use("+rooms.first_free_memory")
    host_one(party)
    erase(party, party.workspaces[CAROL])

    with transaction(party.engine) as conn:
        kept = conn.execute(sa.select(room_free_spent)).mappings().all()
    assert [row["owner_key"] for row in kept] == [
        first_free.owner_key("carol@example.test", PEPPER)
    ]
    back = new_person(party, "carol@example.test")
    with pytest.raises(RoomError) as refused:
        party.app.state.rooms.open_room(back.workspace.id, "Back again")
    assert refused.value.refusal is Refusal.FREE_ROOM_USED


def test_switching_the_memory_on_covers_rooms_already_hosted(party):
    host_one(party)
    assert first_free.remember_spent(party.engine) == 0
    assert count(party, room_free_spent) == 0

    flags.use("+rooms.first_free_memory")
    party.app.state.rooms.purge_guest_data()
    party.app.state.rooms.purge_guest_data()

    assert count(party, room_free_spent) == 1


# Who never gets one, and who must wait ------------------------------------------------------


def test_an_organisation_never_gets_one(party):
    org = new_id()
    with transaction(party.engine) as conn:
        owner = conn.execute(
            sa.select(workspaces.c.owner_user_id).where(workspaces.c.id == party.workspaces[CAROL])
        ).scalar_one()
        conn.execute(
            workspaces.insert().values(
                id=org, name="Venue", kind="business", owner_user_id=owner, created_at=db_now(conn)
            )
        )

    with transaction(party.engine, org) as conn:
        assert first_free.look(conn, org) is None
        assert first_free.entitlement(conn, org).allowed is False
    with pytest.raises(RoomError) as refused:
        party.app.state.rooms.open_room(org, "Venue night")
    assert refused.value.refusal is Refusal.NOT_PREMIUM


def test_an_unverified_email_is_asked_to_verify_and_keeps_its_room(party):
    with transaction(party.engine) as conn:
        conn.execute(
            sa.update(users)
            .where(users.c.email == "carol@example.test")
            .values(email_verified=False)
        )

    with pytest.raises(RoomError) as refused:
        party.app.state.rooms.open_room(party.workspaces[CAROL], "Too soon")

    assert refused.value.refusal is Refusal.VERIFY_EMAIL
    assert count(party, rooms) == 0
    assert count(party, room_free_grants) == 0


def test_a_staff_rule_switches_it_off_for_one_account(party):
    carol = account(party)["user"]["id"]
    with transaction(party.engine) as conn:
        flag_rules.save(
            conn,
            first_free.FLAG,
            [Rule(RuleKind.USERS, {"ids": [carol], "on": False})],
            author="tests",
            reason="first free room test",
        )
    party.app.state.flag_rules.invalidate()

    told = account(party)
    assert told["rooms"] == {"first_free": None}
    assert told["features"]["rooms"] is False
    assert told["feature_locks"]["rooms"] == "premium"
    # the room page is told the same as the account: nothing about a free room
    assert current(party) == {"room": None}
    assert open_room(party).json()["detail"]["code"] == "plan_required"


def test_rooms_switched_off_for_the_account_says_nothing_about_a_free_room(party):
    carol = account(party)["user"]["id"]
    with transaction(party.engine) as conn:
        flag_rules.save(
            conn,
            "rooms",
            [Rule(RuleKind.USERS, {"ids": [carol], "on": False})],
            author="tests",
            reason="first free room test",
        )
    party.app.state.flag_rules.invalidate()

    told = account(party)
    assert told["rooms"] == {"first_free": None}
    assert told["features"]["rooms"] is False
    assert "rooms" not in told["feature_locks"]
    assert current(party) == {"room": None}


# A plan change in the middle ----------------------------------------------------------------


def test_an_upgrade_during_the_free_room_keeps_the_room_and_drops_the_free_talk(party):
    room = open_room(party).json()["room"]["id"]
    premium(party, CAROL)

    told = account(party)
    assert told["entitlement"]["plan"] == "premium"
    assert told["rooms"] == {"first_free": None}
    now = current(party)
    assert now["room"]["room"]["id"] == room
    assert "first_free" not in now
    # still one room at a time, as for any Premium host
    assert open_room(party, name="Two").json()["detail"]["code"] == "already_open"
    end_room(party, room)
    assert open_room(party, name="As Premium").status_code == 201


def test_a_downgrade_during_the_free_room_lets_it_finish_and_it_is_used(party):
    room = open_room(party).json()["room"]["id"]
    override = premium(party, CAROL)
    back_to_free(party, override)

    assert account(party)["rooms"]["first_free"] == "in_use"
    assert current(party)["room"]["room"]["id"] == room
    end_room(party, room)
    assert account(party)["rooms"]["first_free"] == "used"
    assert open_room(party, name="Again").json()["detail"]["code"] == "free_room_used"


def test_a_room_opened_on_premium_is_not_the_free_one_after_a_downgrade(party):
    """A host who leaves Premium with a room open keeps it, with everything it does, and still
    has their free room for another night."""
    override = premium(party, CAROL)
    room = party.open_room(CAROL)["room"]["id"]
    back_to_free(party, override)

    told = account(party)
    assert told["rooms"]["first_free"] == "available"
    assert told["features"]["rooms"] is True
    assert current(party)["room"]["first_free"] is False
    again = open_room(party, name="Second")
    assert again.status_code == 409
    assert again.json()["detail"]["message"] == (
        "You already have a room open. End it to open another."
    )
    end_room(party, room)
    assert account(party)["rooms"]["first_free"] == "available"
    assert open_room(party, name="The free one").json()["first_free"] is True


# Guests of the free room --------------------------------------------------------------------


def join(party, code: str):
    guest = party.guest_client()
    answer = guest.post("/api/guest/join", json={"code": code})
    assert answer.status_code == 201, answer.text
    return guest, answer.json()["room_id"]


def test_guests_of_the_free_room_get_what_a_premium_rooms_guests_get(party):
    opened = open_room(party).json()
    guest, room_id = join(party, opened["code"])

    view = guest.get(f"/api/guest/rooms/{room_id}").json()

    assert view["votes_on"] is True
    assert view["social"]["reactions"] is True
    assert view["social"]["recap"] is True


# The flag off -------------------------------------------------------------------------------


def test_with_the_flag_off_rooms_are_locked_exactly_as_before(party):
    flags.use("-rooms.first_free")

    told = account(party)
    assert told["features"]["rooms"] is False
    assert told["feature_locks"]["rooms"] == "premium"
    assert told["rooms"] == {"first_free": None}
    assert current(party) == {"room": None}
    refused = open_room(party)
    assert refused.status_code == 403
    assert refused.json()["detail"] == {
        "code": "plan_required",
        "message": "Rooms is part of Premium.",
        "flag": "rooms",
        "plan": "premium",
    }
    assert count(party, room_free_grants) == 0


def test_switching_the_flag_off_deletes_nothing_and_on_again_it_is_still_spent(party):
    room = open_room(party).json()["room"]["id"]
    flags.use("-rooms.first_free")

    # like a host who left a plan mid-party: the room carries on, and says nothing of being free
    now = current(party)
    assert now["room"]["room"]["id"] == room
    assert now["room"]["first_free"] is False
    assert "first_free" not in now
    assert account(party)["rooms"] == {"first_free": None}
    end_room(party, room)
    assert open_room(party).json()["detail"]["code"] == "plan_required"

    flags.use(None)
    assert account(party)["rooms"]["first_free"] == "used"
    assert open_room(party).json()["detail"]["code"] == "free_room_used"
