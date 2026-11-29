"""The must-have survey (flags `account.must_have_survey` and `admin.must_have_survey`), through
the real Cloud app: who is asked and when, what is kept, what "Not now" does, that one member
never reaches another's row, and what the data export, account erasure and retention do.

The staff tally is in `test_cloud_must_have_survey_admin.py`.
"""

from __future__ import annotations

import io
import json
import zipfile

import pytest
import sqlalchemy as sa
from cloud_admin_kit import make_world
from cloud_world import HEADERS, signed_up
from must_have_survey_kit import BASE, answered, listened, row_of

from selecta import flags, ratelimit
from selecta.flags import rules as flag_rules
from selecta.flags.matching import Rule, RuleKind
from selecta.identity.deletion_effects import AccountDeletionEffects
from selecta.persistence import db_now, new_id, transaction
from selecta.playback.schema import playback_sessions
from selecta.rooms.schema import rooms
from selecta.survey import must_have
from selecta.survey.schema import MAX_TEXT, must_have_survey

DAY = 86_400.0


@pytest.fixture
def world(cloud_engine):
    # every person in the kit shares one test address, so the survey's own limit is tested apart
    flags.use("-cloud.rate_limits")
    built = make_world(cloud_engine, staff=("owner",))
    yield built
    built.http.__exit__(None, None, None)


def standing(world, who: str = "customer") -> dict:
    answer = world.get(BASE, who=who)
    assert answer.status_code == 200, answer.text
    return answer.json()


# ---- who is asked


def test_a_member_who_has_not_really_listened_is_not_asked_and_cannot_answer(world):
    assert standing(world) == {"survey": "must_have", "ask": False, "state": "not_yet"}
    refused = world.post(BASE, who="customer", feeling="very_disappointed")
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "survey_not_open"
    assert row_of(world.engine, world.users["customer"]) is None


@pytest.mark.parametrize(
    ("days", "each", "asked"),
    [
        ((20, 12, 3), 4, True),  # three days, 17 days apart, 12 transitions
        ((6, 4, 1), 4, False),  # three days, but all inside one week
        ((20, 3), 6, False),  # a week apart, but only two days
        ((20, 12, 3), 2, False),  # three days over a week, but only 6 transitions
    ],
)
def test_use_is_transitions_made_on_three_days_over_at_least_a_week(world, days, each, asked):
    listened(world.engine, world.workspaces["customer"], days=days, each=each)
    assert standing(world)["ask"] is asked
    assert standing(world)["state"] == ("due" if asked else "not_yet")


def test_failed_transitions_are_not_use(world):
    listened(world.engine, world.workspaces["customer"], status="failed")
    assert standing(world)["state"] == "not_yet"


def test_usage_reads_the_transitions_as_the_engine_store_keeps_them(world):
    listened(world.engine, world.workspaces["customer"], days=(20, 12, 3), each=4)
    with transaction(world.engine, world.workspaces["customer"]) as conn:
        found = must_have.usage(conn, world.workspaces["customer"])
    assert (found.blends, found.days) == (12, 3)
    assert 16.9 * DAY < found.span_s < 17.1 * DAY and found.enough


def test_one_members_listening_never_opens_the_survey_for_another(world):
    listened(world.engine, world.workspaces["customer"])
    assert standing(world, "customer")["ask"] is True
    assert standing(world, "customer2")["state"] == "not_yet"


# ---- when


def test_nobody_is_asked_while_a_room_is_open(world):
    workspace = world.workspaces["customer"]
    listened(world.engine, workspace)
    room_id = new_id()
    with transaction(world.engine, workspace) as conn:
        now = db_now(conn)
        conn.execute(rooms.insert().values(
            id=room_id, workspace_id=workspace, name="Saturday", status="open", settings={},
            created_at=now, ends_at=now + 3600))
    assert standing(world) == {"survey": "must_have", "ask": False, "state": "busy"}
    with transaction(world.engine, workspace) as conn:
        conn.execute(rooms.update().where(rooms.c.id == room_id)
                     .values(status="ended", ended_at=db_now(conn)))
    assert standing(world)["ask"] is True


def test_nobody_is_asked_while_their_music_is_playing_on_any_device(world):
    workspace = world.workspaces["customer"]
    listened(world.engine, workspace)
    with transaction(world.engine, workspace) as conn:
        now = db_now(conn)
        conn.execute(playback_sessions.insert().values(
            workspace_id=workspace, state="playing", lease_expires_at=now + 30, updated_at=now))
    assert standing(world)["state"] == "busy"
    # paused is a quiet moment
    with transaction(world.engine, workspace) as conn:
        conn.execute(playback_sessions.update()
                     .where(playback_sessions.c.workspace_id == workspace).values(state="paused"))
    assert standing(world)["ask"] is True
    # and so is "playing" left behind by a speaker that went away: its lease has lapsed
    with transaction(world.engine, workspace) as conn:
        conn.execute(playback_sessions.update()
                     .where(playback_sessions.c.workspace_id == workspace)
                     .values(state="playing", lease_expires_at=db_now(conn) - 60))
    assert standing(world)["ask"] is True


# ---- answering


def test_answers_are_kept_once_with_the_plan_and_the_member_is_never_asked_again(world):
    listened(world.engine, world.workspaces["customer"])
    sent = world.post(BASE, who="customer", feeling="very_disappointed",
                      who_benefits="  Someone hosting at home  ", main_benefit="",
                      improve="Longer blends\nand a sleep timer")
    assert sent.status_code == 200, sent.text
    assert sent.json() == {"recorded": True, "already": False}
    row = row_of(world.engine, world.users["customer"])
    assert row["workspace_id"] == world.workspaces["customer"]
    assert (row["status"], row["feeling"], row["plan_id"]) == ("answered", "very_disappointed",
                                                                "free")
    assert row["who_benefits"] == "Someone hosting at home"
    assert row["main_benefit"] is None
    assert row["improve"] == "Longer blends\nand a sleep timer"
    assert row["answered_at"] is not None
    assert standing(world) == {"survey": "must_have", "ask": False, "state": "answered"}

    again = world.post(BASE, who="customer", feeling="not_disappointed", improve="changed mind")
    assert again.status_code == 200 and again.json() == {"recorded": True, "already": True}
    kept = row_of(world.engine, world.users["customer"])
    assert (kept["feeling"], kept["improve"]) == ("very_disappointed",
                                                  "Longer blends\nand a sleep timer")


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"feeling": "thrilled"},
        {"feeling": "very_disappointed", "improve": "x" * (MAX_TEXT + 1)},
        {"feeling": "very_disappointed", "email": "someone@example.test"},
        {"feeling": ["very_disappointed"]},
    ],
)
def test_answers_that_do_not_fit_are_refused_and_nothing_is_kept(world, body):
    listened(world.engine, world.workspaces["customer"])
    refused = world.post(BASE, who="customer", **body)
    assert refused.status_code == 422, refused.text
    assert row_of(world.engine, world.users["customer"]) is None


def test_the_longest_answer_fits_and_control_characters_are_dropped(world):
    listened(world.engine, world.workspaces["customer"])
    sent = world.post(BASE, who="customer", feeling="somewhat_disappointed",
                      who_benefits="y" * MAX_TEXT, improve="tidy\x00 \x07up\tplease")
    assert sent.status_code == 200, sent.text
    row = row_of(world.engine, world.users["customer"])
    assert len(row["who_benefits"]) == MAX_TEXT
    assert row["improve"] == "tidy up\tplease"


def test_cleaning_an_answer():
    assert must_have.clean(None) is None and must_have.clean(" \n\t ") is None
    assert must_have.clean("  kept  ") == "kept"
    assert len(must_have.clean("z" * (MAX_TEXT + 50))) == MAX_TEXT


# ---- Not now


def test_not_now_asks_once_more_two_weeks_later_and_a_second_ends_it(world):
    listened(world.engine, world.workspaces["customer"])
    first = world.post(f"{BASE}/dismiss", who="customer")
    assert first.status_code == 200, first.text
    assert first.json() == {"dismissals": 1, "ask_again": True}
    assert standing(world)["state"] == "later"

    def move_back(seconds: float) -> None:
        with transaction(world.engine, world.workspaces["customer"]) as conn:
            conn.execute(must_have_survey.update().values(
                last_dismissed_at=must_have_survey.c.last_dismissed_at - seconds))

    move_back(must_have.REASK_AFTER_S - 3600)
    assert standing(world)["state"] == "later"
    move_back(7200)
    assert standing(world)["ask"] is True

    second = world.post(f"{BASE}/dismiss", who="customer")
    assert second.json() == {"dismissals": 2, "ask_again": False}
    assert standing(world) == {"survey": "must_have", "ask": False, "state": "closed"}
    move_back(400 * DAY)
    assert standing(world)["state"] == "closed"
    assert world.post(f"{BASE}/dismiss", who="customer").json()["dismissals"] == 2


def test_two_presses_in_one_asking_count_once(world):
    listened(world.engine, world.workspaces["customer"])
    for _ in range(3):
        pressed = world.post(f"{BASE}/dismiss", who="customer")
        assert pressed.json() == {"dismissals": 1, "ask_again": True}


def test_a_member_who_said_not_now_may_still_answer(world):
    listened(world.engine, world.workspaces["customer"])
    world.post(f"{BASE}/dismiss", who="customer")
    sent = world.post(BASE, who="customer", feeling="somewhat_disappointed")
    assert sent.json() == {"recorded": True, "already": False}
    row = row_of(world.engine, world.users["customer"])
    assert (row["status"], row["dismissals"]) == ("answered", 1)
    # an answer is the end of it: a late "Not now" from another tab changes nothing
    assert world.post(f"{BASE}/dismiss", who="customer").json()["dismissals"] == 1
    assert row_of(world.engine, world.users["customer"])["status"] == "answered"


def test_the_same_press_sent_twice_is_answered_once(world):
    listened(world.engine, world.workspaces["customer"])
    headers = {**world.headers("customer"), "Idempotency-Key": "one-press"}
    first = world.http.post(f"{BASE}/dismiss", headers=headers)
    again = world.http.post(f"{BASE}/dismiss", headers=headers)
    assert first.json() == again.json() == {"dismissals": 1, "ask_again": True}
    assert again.headers.get("Idempotent-Replayed") == "true"


# ---- tenancy, flags and limits


def test_one_member_never_reads_or_changes_anothers_row(world):
    listened(world.engine, world.workspaces["customer"])
    listened(world.engine, world.workspaces["customer2"])
    world.post(BASE, who="customer", feeling="very_disappointed", improve="mine")
    assert standing(world, "customer2")["ask"] is True
    world.post(f"{BASE}/dismiss", who="customer2")
    assert row_of(world.engine, world.users["customer"])["improve"] == "mine"
    assert row_of(world.engine, world.users["customer2"])["status"] == "dismissed"
    # naming the other member's workspace looks like naming one that does not exist
    for method, path in (("GET", BASE), ("POST", BASE), ("POST", f"{BASE}/dismiss")):
        headers = {**world.headers("customer2"), "X-Workspace-ID": world.workspaces["customer"]}
        refused = world.http.request(method, path, headers=headers,
                                     json={"feeling": "not_disappointed"})
        assert refused.status_code == 404, (method, path, refused.text)
        assert refused.json()["detail"]["code"] == "workspace_not_found"
    assert row_of(world.engine, world.users["customer"])["feeling"] == "very_disappointed"


def test_a_signed_out_caller_is_refused(world):
    assert world.http.get(BASE).status_code == 401
    assert world.http.post(BASE, json={"feeling": "very_disappointed"}).status_code == 401


def test_with_the_flag_off_in_the_build_nobody_is_asked_and_answers_stay(world):
    listened(world.engine, world.workspaces["customer"])
    world.post(BASE, who="customer", feeling="very_disappointed")
    flags.use("-cloud.rate_limits -account.must_have_survey")
    for method, path in (("GET", BASE), ("POST", BASE), ("POST", f"{BASE}/dismiss")):
        refused = world.http.request(method, path, headers=world.headers("customer"),
                                     json={"feeling": "very_disappointed"})
        assert refused.status_code == 403, (method, path, refused.text)
        assert refused.json()["code"] == "flag_off"
    assert row_of(world.engine, world.users["customer"])["feeling"] == "very_disappointed"
    account = world.get("/api/account", who="customer").json()
    assert account["features"]["account.must_have_survey"] is False


def test_staff_can_switch_the_survey_off_for_one_member(world):
    listened(world.engine, world.workspaces["customer"])
    listened(world.engine, world.workspaces["customer2"])
    with transaction(world.engine) as conn:
        off = Rule(RuleKind.USERS, {"ids": [world.users["customer"]], "on": False})
        flag_rules.save(conn, must_have.FLAG, (off,), author="setup", reason="not this member")
    world.http.app.state.flag_rules.invalidate()
    refused = world.get(BASE, who="customer")
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "flag_off"
    assert standing(world, "customer2")["ask"] is True


def test_the_routes_are_owned_by_their_flags_and_writes_have_their_own_limit():
    owners = flags.route_owners()
    for route in ("GET /api/account/survey", "POST /api/account/survey",
                  "POST /api/account/survey/dismiss"):
        assert owners[route] == must_have.FLAG
    for route in ("GET /api/admin/survey/must-have", "GET /api/admin/survey/must-have/answers"):
        assert owners[route] == "admin.must_have_survey"
    registry = flags.registry()
    assert registry["admin.must_have_survey"].requires == ("admin.console",)
    assert registry[must_have.FLAG].modes == ("cloud",)
    assert flags.problems() == []
    for path in ("/api/account/survey", "/api/account/survey/dismiss"):
        rule = ratelimit._strict(path, "POST")
        assert rule is not None and rule.name == "survey" and rule.burst <= 5
    assert ratelimit._strict("/api/account/survey", "GET") is None


def test_the_survey_limit_refuses_a_flood_with_plain_words(cloud_engine):
    built = make_world(cloud_engine, staff=("owner",))
    try:
        listened(built.engine, built.workspaces["customer"])
        answers = [built.post(f"{BASE}/dismiss", who="customer").status_code for _ in range(8)]
        assert answers[0] == 200 and 429 in answers
        refused = built.post(f"{BASE}/dismiss", who="customer")
        assert refused.status_code == 429
        assert refused.json()["detail"]["code"] == "rate_limited"
        assert int(refused.headers["Retry-After"]) >= 1
        assert row_of(built.engine, built.users["customer"])["dismissals"] == 1
    finally:
        built.http.__exit__(None, None, None)


# ---- the data export, erasure and retention


def test_the_data_export_holds_the_members_own_answers(tmp_path, monkeypatch):
    flags.use("-cloud.rate_limits")
    with signed_up(tmp_path, monkeypatch) as account:
        def survey() -> tuple[dict, dict]:
            got = account.client.get("/api/account/export", headers=HEADERS)
            assert got.status_code == 200, got.text
            with zipfile.ZipFile(io.BytesIO(got.content)) as archive:
                return (json.loads(archive.read("survey.json")),
                        json.loads(archive.read("manifest.json")))

        before, manifest = survey()
        assert before == {"must_have": None}
        assert "have not answered" in manifest["survey"]

        listened(account.engine, account.workspace_id)
        sent = account.client.post(BASE, headers=HEADERS, json={
            "feeling": "somewhat_disappointed", "main_benefit": "My old files feel new"})
        assert sent.status_code == 200, sent.text
        after, manifest = survey()
        mine = after["must_have"]
        assert mine["status"] == "answered"
        assert mine["how_would_you_feel_without_selectadj"] == "somewhat_disappointed"
        assert mine["main_benefit"] == "My old files feel new"
        assert mine["who_would_benefit_most"] is None and mine["plan_when_answered"] == "free"
        assert "survey.json" in manifest["survey"]


def test_account_erasure_removes_the_persons_answers_everywhere(world):
    listened(world.engine, world.workspaces["customer"])
    world.post(BASE, who="customer", feeling="very_disappointed", improve="kept until I leave")
    answered(world.engine, world.workspaces["customer2"], world.users["customer2"])
    # a row of theirs in a workspace they do not own, as a member of someone else's would have
    answered(world.engine, world.workspaces["customer2"], world.users["customer"],
             feeling="not_disappointed")
    with transaction(world.engine) as conn:
        AccountDeletionEffects._clear_user_references(conn, world.users["customer"])
        remaining = AccountDeletionEffects._remaining_user_references(conn, world.users["customer"])
        left = conn.execute(sa.select(must_have_survey.c.user_id)).scalars().all()
    assert not [name for name in remaining if name.startswith("must_have_survey")]
    assert left == [world.users["customer2"]]


def test_answers_past_their_keeping_time_are_removed_and_the_member_is_not_asked_again(world):
    workspace, user = world.workspaces["customer"], world.users["customer"]
    listened(world.engine, workspace)
    world.post(BASE, who="customer", feeling="very_disappointed", improve="old words")
    answered(world.engine, world.workspaces["customer2"], world.users["customer2"])
    with transaction(world.engine) as conn:
        now = db_now(conn)
        assert must_have.expire(conn, now + must_have.RETENTION_S - DAY) == 0
        conn.execute(must_have_survey.update().where(must_have_survey.c.user_id == user)
                     .values(answered_at=now - must_have.RETENTION_S - DAY))
        assert must_have.expire(conn) == 1
        assert must_have.expire(conn) == 0
    row = row_of(world.engine, user)
    assert row["status"] == "expired"
    assert [row[name] for name in ("feeling", "who_benefits", "main_benefit", "improve",
                                   "plan_id")] == [None] * 5
    assert standing(world)["state"] == "answered"
    assert world.post(BASE, who="customer", feeling="not_disappointed").json()["already"] is True
    assert row_of(world.engine, world.users["customer2"])["status"] == "answered"
    with transaction(world.engine, workspace) as conn:
        assert must_have.export_row(conn, workspace, user)["status"] == "expired"
