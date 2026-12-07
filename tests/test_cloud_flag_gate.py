"""Route guard coverage for ADR-0414's account-targeted Cloud flags."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from cloud_helpers import grant_hosted_media
from cloud_party import ALICE, CAROL, auth
from fastapi import HTTPException
from fastapi.routing import APIRoute

from selecta.flags import cloud_gate, targeting
from selecta.flags import rules as flag_rules
from selecta.flags.matching import Rule, RuleKind
from selecta.persistence import transaction
from selecta.work.catalogue import CATALOGUE

pytest_plugins = ("cloud_party",)


def test_every_cloud_route_and_worker_job_has_a_valid_owned_cloud_flag(party):
    registry = cloud_gate.flags.registry()
    owners = cloud_gate.flags.route_owners()
    served = {
        f"{method} {route.path}"
        for route in party.app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api/")
        for method in route.methods
    }

    assert served, "the Cloud API should serve customer and staff routes"
    assert served <= set(owners), f"Cloud routes without a flag: {sorted(served - set(owners))}"
    for route in served:
        flag_id = owners[route]
        assert flag_id in registry
        assert "cloud" in registry[flag_id].modes, f"{route} belongs to non-Cloud flag {flag_id}"
    for job in CATALOGUE.values():
        assert job.flag_id is not None, f"{job.name} needs an owning feature flag"
        assert job.flag_id in registry, f"{job.name} names unknown flag {job.flag_id}"
        assert "cloud" in registry[job.flag_id].modes, (
            f"{job.name} is Cloud work but {job.flag_id} is not a Cloud flag"
        )


def test_a_plan_locked_route_names_the_plan_that_unlocks_it(party):
    # without the one free room a Free account would otherwise open here (rooms.first_free)
    cloud_gate.flags.use("-rooms.first_free")
    answer = party.client.post(
        "/api/rooms", headers=auth(CAROL), json={"name": "Free account room"}
    )

    assert answer.status_code == 403
    assert answer.json()["detail"] == {
        "code": "plan_required",
        "message": "Rooms is part of Premium.",
        "flag": "rooms",
        "plan": "premium",
    }


@pytest.mark.parametrize(
    "layer",
    [
        targeting.Layer.BUILD,
        targeting.Layer.MODE,
        targeting.Layer.RULES,
        targeting.Layer.REQUIRES,
        targeting.Layer.USER,
    ],
)
def test_non_plan_refusals_use_the_stable_flag_off_code(monkeypatch, layer):
    monkeypatch.setattr(
        cloud_gate,
        "decide",
        lambda *_args, **_kwargs: targeting.Decision(False, layer, "test_off"),
    )

    with pytest.raises(HTTPException) as raised:
        cloud_gate.require(None, None, "rooms", None)

    assert raised.value.status_code == 403
    assert raised.value.detail == {
        "code": "flag_off",
        "message": "Rooms isn't available on this account right now.",
        "flag": "rooms",
    }


def test_an_allowed_decision_returns_without_an_error(monkeypatch):
    monkeypatch.setattr(
        cloud_gate,
        "decide",
        lambda *_args, **_kwargs: targeting.Decision(True, targeting.Layer.RULES, "default"),
    )

    assert cloud_gate.require(None, SimpleNamespace(), "rooms", None) is None


def _rules(party, flag_id: str, rules) -> None:
    with transaction(party.engine) as conn:
        flag_rules.save(conn, flag_id, rules, author="tests", reason="account gate test")
    party.app.state.flag_rules.invalidate()


def test_a_kill_switch_refuses_every_routes_feature_for_every_account(party):
    """SC-0414-03/05: the API agrees with the page. A rule or kill switch that switches a feature
    off for an account refuses that feature's routes for it, not only the build's flags; found
    by the admin Flags page browser test, where Labs stayed reachable under a kill switch."""
    assert party.client.get("/api/account/labs", headers=auth(ALICE)).status_code == 200
    _rules(party, "account.labs", [Rule(RuleKind.KILL_SWITCH, {})])
    for token in (ALICE, CAROL):
        answer = party.client.get("/api/account/labs", headers=auth(token))
        assert answer.status_code == 403
        assert answer.json()["detail"]["code"] == "flag_off"
    _rules(party, "account.labs", [])
    assert party.client.get("/api/account/labs", headers=auth(CAROL)).status_code == 200


def test_a_rule_for_one_account_refuses_only_that_account(party):
    grant_hosted_media(party.engine, party.app)  # uploads need the hosted-media grant
    carol = party.client.get("/api/account", headers=auth(CAROL)).json()["user"]["id"]
    _rules(party, "cloud.uploads", [Rule(RuleKind.USERS, {"ids": [carol], "on": False})])
    refused = party.client.get("/api/uploads", headers=auth(CAROL))
    assert refused.status_code == 403
    assert refused.json()["detail"] == {
        "code": "flag_off",
        "message": "Cloud uploads isn't available on this account right now.",
        "flag": "cloud.uploads",
    }
    assert party.client.get("/api/uploads", headers=auth(ALICE)).status_code == 200
    # Core features can't be targeted, so the account page always answers.
    assert party.client.get("/api/account", headers=auth(CAROL)).status_code == 200


def test_one_reading_of_an_account_answers_as_each_question_asked_alone(party, monkeypatch):
    """`cloud_gate.Reading` is what the account middleware asks; `decide`, `answers` and
    `require` are what everything else asks. They must never disagree, for an account on a plan
    with Rooms, one without, and one a rule switches a feature off for."""
    grant_hosted_media(party.engine, party.app)
    carol = party.client.get("/api/account", headers=auth(CAROL)).json()["user"]["id"]
    _rules(party, "cloud.uploads", [Rule(RuleKind.USERS, {"ids": [carol], "on": False})])
    compared: list[str] = []

    class Compared(cloud_gate.Reading):
        def __init__(self, conn, principal, rules) -> None:
            super().__init__(conn, principal, rules)
            for flag_id in cloud_gate.flags.registry():
                alone = cloud_gate.decide(conn, principal, flag_id, rules)
                assert self.decide(flag_id) == alone, flag_id
            assert self.answers() == cloud_gate.answers(conn, principal, rules)
            compared.append(principal.user.id)

    monkeypatch.setattr(cloud_gate, "Reading", Compared)
    assert party.client.get("/api/uploads", headers=auth(ALICE)).status_code == 200
    assert party.client.get("/api/uploads", headers=auth(CAROL)).status_code == 403
    assert len(set(compared)) == 2


def test_a_signed_in_request_reads_the_accounts_plan_once(party):
    """The middleware asks two or three questions of the account on every signed-in request
    (every flag's answer, the cohort, the route's own feature). Each read the plan, the rules
    and the person's choices again: 12 statements for a refused request where 9 do
    (SQLite, 2026-11-30; on PostgreSQL each is a round trip)."""
    import sqlalchemy as sa

    carol = party.client.get("/api/account", headers=auth(CAROL)).json()["user"]["id"]
    _rules(party, "account.labs", [Rule(RuleKind.USERS, {"ids": [carol], "on": False})])
    party.client.get("/api/account/labs", headers=auth(CAROL))  # the rules cache is warm
    seen: list[str] = []

    def note(conn, cursor, statement, parameters, context, executemany) -> None:
        seen.append(statement)

    sa.event.listen(party.engine, "before_cursor_execute", note)
    try:
        answer = party.client.get("/api/account/labs", headers=auth(CAROL))
    finally:
        sa.event.remove(party.engine, "before_cursor_execute", note)

    assert answer.status_code == 403
    assert sum("FROM entitlement_snapshots" in text for text in seen) == 1
    assert sum("FROM user_flag_preferences" in text for text in seen) == 1


def _statements(party, call) -> tuple[object, list[str]]:
    import sqlalchemy as sa

    seen: list[str] = []

    def note(conn, cursor, statement, parameters, context, executemany) -> None:
        seen.append(statement)

    sa.event.listen(party.engine, "before_cursor_execute", note)
    try:
        answer = call()
    finally:
        sa.event.remove(party.engine, "before_cursor_execute", note)
    return answer, seen


def test_a_signed_in_request_resolves_its_account_once(party):
    """The middleware's principal is kept for the route (T-20261130-252a): one read of the
    user, the session's revocation and the workspace per request, not two or three."""
    grant_hosted_media(party.engine, party.app)
    party.client.get("/api/uploads", headers=auth(ALICE))  # warm the rules cache
    answer, seen = _statements(party, lambda: party.client.get("/api/uploads", headers=auth(ALICE)))

    assert answer.status_code == 200
    assert sum("FROM session_revocations" in text for text in seen) == 1
    assert sum("FROM users" in text and "auth_subject" in text for text in seen) == 1


def test_a_read_only_request_reuses_the_accounts_reading_and_a_write_reads_again():
    """A GET whose route gates itself reuses the middleware's reading of the plan and the
    person's choices; a write reads them again, so it sees anything it changed."""
    from selecta.identity import request_scope

    principal = SimpleNamespace(
        workspace=SimpleNamespace(id="w"), user=SimpleNamespace(id="u")
    )
    held = ("context", {"entitled": frozenset()}, "plan")
    token = request_scope.REQUEST_METHOD.set("GET")
    try:
        with request_scope.kept(None, None, principal, held):
            assert request_scope.account_read_for(principal) is held
            other = SimpleNamespace(workspace=SimpleNamespace(id="w"), user=SimpleNamespace(id="v"))
            assert request_scope.account_read_for(other) is None
        request_scope.REQUEST_METHOD.set("POST")
        with request_scope.kept(None, None, principal, held):
            assert request_scope.account_read_for(principal) is None
    finally:
        request_scope.REQUEST_METHOD.reset(token)
    assert request_scope.account_read_for(principal) is None


def test_the_flag_guard_walks_the_route_list_once_per_request(party, monkeypatch):
    """The build guard, the account middleware and the strict check share one match of the
    request's route (T-20261130-13d6)."""
    walks: list[str] = []
    real = APIRoute.matches

    def counted(self, scope):
        if self.path == "/api/uploads":
            walks.append(scope["method"])
        return real(self, scope)

    grant_hosted_media(party.engine, party.app)
    monkeypatch.setattr(APIRoute, "matches", counted)
    assert party.client.get("/api/uploads", headers=auth(ALICE)).status_code == 200
    # once for the guards between them, once more for FastAPI's own dispatch
    assert len(walks) == 2
