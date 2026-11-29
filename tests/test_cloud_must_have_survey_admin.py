"""The staff console's must-have survey tally (flag `admin.must_have_survey`): the counts and the
share against the 40% bar, by plan, what members wrote, and who may read each.
"""

from __future__ import annotations

import time

import pytest
from cloud_admin_kit import audit_actions, make_world
from must_have_survey_kit import BASE, DAY, TALLY, answered, listened

from selecta import flags
from selecta.identity import accounts
from selecta.identity.schema import users
from selecta.identity.tokens import Claims
from selecta.persistence import db_now, transaction
from selecta.survey import must_have
from selecta.survey.schema import FEELINGS

VERY, SOMEWHAT, NOT, GONE = FEELINGS


@pytest.fixture
def world(cloud_engine):
    flags.use("-cloud.rate_limits")
    # view mode: the tally is read only, so nobody has pressed "Make changes"
    built = make_world(cloud_engine, staff=("owner", "auditor", "support"), changes=False)
    yield built
    built.http.__exit__(None, None, None)


def member(world, name: str) -> tuple[str, str]:
    """A signed-up member: (workspace id, user id)."""
    now = time.time()
    claims = Claims(f"subject-{name}", now, now + 3000, email=f"{name}@example.test",
                    email_verified=True)
    with transaction(world.engine) as conn:
        made = accounts.provision(conn, claims, age_confirmed=True)
    return made.workspace.id, made.user.id


def fill(world, feelings: dict[str, int], *, plan: str = "free", prefix: str = "m", **words):
    people = []
    for feeling, count in feelings.items():
        for index in range(count):
            workspace, user = member(world, f"{prefix}-{feeling}-{index}")
            answered(world.engine, workspace, user, feeling=feeling, plan=plan, **words)
            people.append(user)
    return people


def tally(world, who: str = "owner") -> dict:
    answer = world.get(TALLY, who=who)
    assert answer.status_code == 200, answer.text
    return answer.json()["tally"]


def test_before_anyone_answers_the_tally_says_so_without_a_made_up_share(world):
    found = tally(world)
    assert found["all"]["answered"] == 0 and found["all"]["still_using"] == 0
    assert found["all"]["share_very"] is None and found["all"]["share_very_of_all"] is None
    assert found["all"]["meets_bar"] is False and found["all"]["enough_answers"] is False
    assert found["all"]["counts"] == dict.fromkeys(FEELINGS, 0)
    assert found["plans"] == {} and found["not_now"] == {"once": 0, "closed": 0}
    assert (found["bar"], found["min_sample"]) == (0.4, 40)
    assert found["asked_after"] == {"blends": 8, "days": 3, "span_days": 7.0}


def test_the_share_is_very_disappointed_among_members_who_still_use_it(world):
    fill(world, {VERY: 5, SOMEWHAT: 3, NOT: 1, GONE: 1})
    everyone = tally(world)["all"]
    assert everyone["counts"] == {VERY: 5, SOMEWHAT: 3, NOT: 1, GONE: 1}
    assert (everyone["answered"], everyone["still_using"]) == (10, 9)
    assert everyone["share_very"] == pytest.approx(5 / 9)
    assert everyone["share_very_of_all"] == pytest.approx(0.5)
    assert everyone["meets_bar"] is True
    assert everyone["enough_answers"] is False


def test_under_the_bar_and_enough_answers(world):
    fill(world, {VERY: 15, SOMEWHAT: 20, NOT: 6})
    everyone = tally(world)["all"]
    assert everyone["share_very"] == pytest.approx(15 / 41)
    assert everyone["meets_bar"] is False and everyone["enough_answers"] is True


def test_the_tally_is_also_split_by_the_plan_each_member_was_on(world):
    fill(world, {VERY: 1, SOMEWHAT: 3}, plan="free", prefix="f")
    fill(world, {VERY: 3, NOT: 1}, plan="premium", prefix="p")
    found = tally(world)
    assert sorted(found["plans"]) == ["free", "premium"]
    free, premium = found["plans"]["free"], found["plans"]["premium"]
    assert (free["answered"], free["share_very"], free["label"]) == (4, 0.25, "Free")
    assert (premium["answered"], premium["share_very"], premium["label"]) == (4, 0.75, "Premium")
    assert free["meets_bar"] is False and premium["meets_bar"] is True
    assert found["all"]["answered"] == 8 and found["all"]["share_very"] == 0.5


def test_not_now_is_counted_apart_from_answers(world):
    once_ws, once = member(world, "once")
    closed_ws, closed = member(world, "closed")
    with transaction(world.engine, once_ws) as conn:
        must_have.dismiss(conn, workspace_id=once_ws, user_id=once, now=db_now(conn))
    with transaction(world.engine, closed_ws) as conn:
        now = db_now(conn)
        must_have.dismiss(conn, workspace_id=closed_ws, user_id=closed, now=now - 30 * DAY)
        must_have.dismiss(conn, workspace_id=closed_ws, user_id=closed, now=now)
    found = tally(world)
    assert found["not_now"] == {"once": 1, "closed": 1}
    assert found["all"]["answered"] == 0


def test_an_account_being_deleted_is_not_counted_or_quoted(world):
    people = fill(world, {VERY: 2, SOMEWHAT: 1}, improve="louder")
    with transaction(world.engine) as conn:
        conn.execute(users.update().where(users.c.id == people[0])
                     .values(deleted_at=db_now(conn)))
    assert tally(world)["all"]["counts"][VERY] == 1
    page = world.get(f"{TALLY}/answers", who="owner", feeling=VERY).json()["page"]
    assert page["total"] == 1


def test_what_members_wrote_comes_newest_first_without_naming_anyone(world):
    old_ws, old = member(world, "old")
    new_ws, new = member(world, "new")
    quiet_ws, quiet = member(world, "quiet")
    other_ws, other = member(world, "other")
    answered(world.engine, old_ws, old, ago=5 * DAY, who_benefits="Hosts", plan="premium")
    answered(world.engine, new_ws, new, ago=DAY, main_benefit="No dead air", improve="Timer")
    answered(world.engine, quiet_ws, quiet)  # chose an answer, wrote nothing
    answered(world.engine, other_ws, other, feeling=SOMEWHAT, improve="Cheaper")
    got = world.get(f"{TALLY}/answers", who="owner", feeling=VERY)
    assert got.status_code == 200, got.text
    page = got.json()["page"]
    assert (page["feeling"], page["total"], page["next_offset"]) == (VERY, 2, None)
    assert [row["main_benefit"] for row in page["answers"]] == ["No dead air", None]
    assert [row["plan"] for row in page["answers"]] == ["free", "premium"]
    assert set(page["answers"][0]) == {"answered_at", "plan", "who_benefits", "main_benefit",
                                       "improve"}
    for secret in (old, new, old_ws, new_ws, "example.test"):
        assert secret not in got.text
    premium = world.get(f"{TALLY}/answers", who="owner", feeling=VERY, plan="premium")
    assert [row["who_benefits"] for row in premium.json()["page"]["answers"]] == ["Hosts"]
    held_back = world.get(f"{TALLY}/answers", who="owner", feeling=SOMEWHAT).json()["page"]
    assert [row["improve"] for row in held_back["answers"]] == ["Cheaper"]


def test_what_members_wrote_is_paged(world):
    for index in range(5):
        workspace, user = member(world, f"paged-{index}")
        answered(world.engine, workspace, user, ago=index * 60.0, improve=f"idea {index}")
    first = world.get(f"{TALLY}/answers", who="owner", feeling=VERY, limit=2).json()["page"]
    assert [row["improve"] for row in first["answers"]] == ["idea 0", "idea 1"]
    assert (first["total"], first["next_offset"]) == (5, 2)
    last = world.get(f"{TALLY}/answers", who="owner", feeling=VERY, limit=2, offset=4)
    assert [row["improve"] for row in last.json()["page"]["answers"]] == ["idea 4"]
    assert last.json()["page"]["next_offset"] is None
    for bad in ({"limit": 0}, {"limit": 51}, {"offset": -1}):
        assert world.get(f"{TALLY}/answers", who="owner", feeling=VERY, **bad).status_code == 422
    assert world.get(f"{TALLY}/answers", who="owner").status_code == 422
    wrong = world.get(f"{TALLY}/answers", who="owner", feeling="thrilled")
    assert wrong.status_code == 400 and wrong.json()["detail"]["code"] == "bad_feeling"


def test_counts_need_the_overview_and_members_words_need_customer_records(world):
    fill(world, {VERY: 1}, improve="private words")
    # an Auditor reads the overview but opens no customer: counts, never the words
    assert tally(world, "auditor")["all"]["answered"] == 1
    refused = world.get(f"{TALLY}/answers", who="auditor", feeling=VERY)
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"]["code"] == "forbidden"
    assert "private words" not in refused.text
    # Support opens customer records, so it may read what members wrote
    allowed = world.get(f"{TALLY}/answers", who="support", feeling=VERY)
    assert allowed.status_code == 200
    assert allowed.json()["page"]["answers"][0]["improve"] == "private words"


def test_reading_members_words_is_in_the_audit_log_and_the_counts_are_not(world):
    fill(world, {VERY: 1}, improve="words")
    tally(world, "owner")
    assert audit_actions(world.engine, action="platform.dashboard.read") == []
    assert audit_actions(world.engine, action="accounts.read_metadata") == []
    world.get(f"{TALLY}/answers", who="owner", feeling=VERY)
    [event] = audit_actions(world.engine, action="accounts.read_metadata")
    assert (event["actor_id"], event["result"]) == (world.users["owner"], "allow")
    world.get(f"{TALLY}/answers", who="auditor", feeling=VERY)
    denied = audit_actions(world.engine, action="accounts.read_metadata", result="deny")
    assert [row["actor_id"] for row in denied] == [world.users["auditor"]]


def test_a_customer_or_staff_without_an_admin_session_reads_nothing(world):
    fill(world, {VERY: 1}, improve="words")
    for path in (TALLY, f"{TALLY}/answers?feeling={VERY}"):
        refused = world.http.get(path, headers=world.headers("customer"))
        assert refused.status_code == 401, refused.text
        assert refused.json()["detail"]["code"] == "admin_session_required"
        bare = world.http.get(path, headers={"Authorization": "Bearer owner"})
        assert bare.status_code == 401
        forged = world.http.get(path, headers={**world.headers("customer"),
                                               "X-Admin-Session": world.sessions["owner"]})
        assert forged.status_code == 401, forged.text
        assert world.http.get(path).status_code == 401


def test_the_page_flag_can_be_off_while_members_are_still_asked(world):
    listened(world.engine, world.workspaces["customer"])
    flags.use("-cloud.rate_limits -admin.must_have_survey")
    for path in (TALLY, f"{TALLY}/answers?feeling={VERY}"):
        refused = world.http.get(path, headers=world.headers("owner"))
        assert refused.status_code == 403 and refused.json()["code"] == "flag_off"
    asked = world.get(BASE, who="customer")
    assert asked.status_code == 200 and asked.json()["ask"] is True
