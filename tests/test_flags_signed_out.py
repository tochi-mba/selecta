"""The landing page's features are decided before anyone signs in, by the build alone."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from selecta import flags
from selecta.flags import signed_out

ROOT = Path(__file__).parent.parent
PUBLIC_READS = {"billing.live_prices": ("GET /api/billing/prices",)}


@pytest.fixture(autouse=True)
def _build_flags():
    yield
    flags.use(None)


def test_every_signed_out_flag_is_a_cloud_release_flag_that_can_be_turned_off():
    registry = flags.registry()
    assert len(set(signed_out.SIGNED_OUT)) == len(signed_out.SIGNED_OUT)
    for flag_id in signed_out.SIGNED_OUT:
        flag = registry[flag_id]
        assert flag.modes == ("cloud",), flag_id
        assert flag.core is None, flag_id
        assert flag.kind == "release", flag_id
        # the parts of the page ask the service for nothing, so no route may hide behind one;
        # the one exception is the price list, a read that is open to everyone and holds no
        # account data (tests/test_cloud_live_prices.py)
        assert flag.routes == PUBLIC_READS.get(flag_id, ()), flag_id
        assert "flags/signed_out.py" in flag.about, flag_id


# The landing parts that show what billing sells follow the billing flag that sells it, and ship
# off as it does; with both on, every signed-out part is on.
SOLD = ("cloud.welcome_plans_dual", "cloud.welcome_storage_addons", "cloud.welcome_party_pass")
BILLING = ("billing.plans_v3", "billing.storage_addons", "billing.party_pass")
SELLING = " ".join(f"+{flag_id}" for flag_id in (*BILLING, *SOLD))


def test_the_answers_follow_the_build_and_name_nothing_else():
    flags.use("")
    said = signed_out.answers()
    assert {flag_id for flag_id, on in said.items() if not on} == set(SOLD)
    flags.use(SELLING)
    assert signed_out.answers() == dict.fromkeys(signed_out.SIGNED_OUT, True)
    flags.use(f"{SELLING} -cloud.try_blend -cloud.welcome_prices")
    said = signed_out.answers()
    assert said["cloud.try_blend"] is False
    assert said["cloud.welcome_prices"] is False
    assert said["cloud.welcome_jobs"] is True
    assert set(said) == set(signed_out.SIGNED_OUT)
    flags.use("minimal")
    assert signed_out.answers() == dict.fromkeys(signed_out.SIGNED_OUT, False)


def test_the_landing_page_reads_the_same_flags_the_service_says():
    """`web/src/cloud/welcome/landingFlags.ts` lists them by hand; the two must not drift."""
    source = (ROOT / "web/src/cloud/welcome/landingFlags.ts").read_text("utf-8")
    listed = re.search(r"LANDING_FLAGS = \[(.*?)\]", source, re.S)
    assert listed, "landingFlags.ts no longer lists LANDING_FLAGS"
    assert tuple(re.findall(r"'([a-z_.]+)'", listed.group(1))) == signed_out.SIGNED_OUT


def test_no_promise_on_the_landing_page_outruns_the_flag_that_describes_it():
    """The promises flag names exactly the three the planner check found guaranteed."""
    shell = json.loads((ROOT / "src/selecta/flags/cloud_shell.json").read_text("utf-8"))
    about = shell["flags"]["cloud.welcome_promises"]["about"]
    for kept in ("same song twice", "Never play", "pitch"):
        assert kept in about
    for dropped in ("vocals", "first verse", "clashing", "ending", "30 seconds"):
        assert dropped not in about


def test_the_v3_plans_on_the_landing_page_need_the_plans_this_build_sells():
    """Plus and Pro, the storage add-on and the pass are shown only when billing sells them."""
    flags.use("+billing.plans_v3 +billing.party_pass")
    # the billing flags alone do not put anything on the landing page
    assert not any(signed_out.answers()[flag_id] for flag_id in SOLD)
    flags.use(
        "+billing.plans_v3 +billing.party_pass +cloud.welcome_plans_dual +cloud.welcome_party_pass"
    )
    said = signed_out.answers()
    assert said["cloud.welcome_plans_dual"] is True
    assert said["cloud.welcome_party_pass"] is True
    # the add-on is for accounts with the hosted grant, so it needs its own flag and billing's
    assert said["cloud.welcome_storage_addons"] is False
    flags.use(f"{SELLING} -billing.plans_v3")
    said = signed_out.answers()
    assert not any(said[flag_id] for flag_id in SOLD)


def _snapshot(**rules):
    from selecta.flags.matching import Rule, RuleSnapshot

    return RuleSnapshot(7, {flag_id.replace("__", "."): tuple(Rule.from_dict(r) for r in found)
                            for flag_id, found in rules.items()})


def test_a_kill_switch_or_a_schedule_for_everyone_reaches_visitors():
    """T-20261129-b463: rules that name no one reach the landing page; the rest can't."""
    flags.use(SELLING)
    killed = signed_out.answers(_snapshot(cloud__try_blend=[{"kind": "kill_switch"}]), now=100.0)
    assert killed["cloud.try_blend"] is False and killed["cloud.welcome_jobs"] is True
    disabled = _snapshot(cloud__try_blend=[{"kind": "kill_switch", "enabled": False}])
    assert signed_out.answers(disabled, now=100.0)["cloud.try_blend"] is True
    window = _snapshot(cloud__welcome_lucy=[{"kind": "schedule", "params": {"from": 50,
                                                                             "until": 150}}])
    assert signed_out.answers(window, now=100.0)["cloud.welcome_lucy"] is True
    assert signed_out.answers(window, now=200.0)["cloud.welcome_lucy"] is False
    # a rule for accounts, plans or a share of accounts never decides for a visitor
    named = _snapshot(cloud__try_blend=[
        {"kind": "segment", "params": {"plans": ["free"], "on": False}},
        {"kind": "percentage", "params": {"percent": 10, "salt": "x"}},
        {"kind": "workspaces", "params": {"ids": ["w1"], "on": False}},
        {"kind": "schedule", "params": {"until": 50, "plans": ["free"]}}])
    assert signed_out.answers(named, now=100.0)["cloud.try_blend"] is True
    # rules only switch off: a feature the build leaves off stays off
    flags.use(f"{SELLING} -cloud.try_blend")
    window = _snapshot(cloud__try_blend=[{"kind": "schedule", "params": {"from": 50}}])
    assert signed_out.answers(window, now=100.0)["cloud.try_blend"] is False


def test_status_says_a_kill_switch_without_reading_the_database(cloud_engine):
    from cloud_admin_kit import make_world

    from selecta.flags import rules as flag_rules
    from selecta.flags.matching import Rule
    from selecta.persistence import transaction

    world = make_world(cloud_engine, staff=("owner",))
    try:
        assert world.http.get("/api/status").json()["flags"]["cloud.try_blend"] is True
        with transaction(cloud_engine) as conn:
            flag_rules.save(conn, "cloud.try_blend", [Rule.from_dict({"kind": "kill_switch"})],
                            author="test", reason="landing test")
        cache = world.http.app.state.flag_rules
        cache.refresh_if_newer()
        assert cache.held() is not None
        assert world.http.get("/api/status").json()["flags"]["cloud.try_blend"] is False
    finally:
        world.http.__exit__(None, None, None)
