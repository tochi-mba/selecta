"""People, invitations, offboarding, the overview and setup (ADR-0452, ADR-0453 D2/D6).

A small app over the real tables with a fake principal, so each case names who is asking.
Roles follow ADR-0452: owners and admins manage everyone, a venue manager invites staff and
viewers at their own venue only, staff manage nobody. Another organisation, or a venue outside
the caller's scope, answers 404 exactly like a missing one.
"""

from __future__ import annotations

import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from support.business_people_routes import (
    ALEX,
    EMAILS,
    OTHER,
    OWNER,
    SAM,
    _Directory,
    _join,
    _Principal,
    _sso,
    _User,
    _Workspace,
    check_directory_sync_deactivation_offboards_the_member,
    check_pin_names_the_person_and_locks_after_five_wrong_tries,
    check_removing_someone_signs_them_out_and_keeps_kiosks,
    check_the_last_owner_cannot_be_removed,
    fixture_client_for,  # noqa: F401
    fixture_flags_on,  # noqa: F401
    fixture_outbox,  # noqa: F401
    fixture_world,  # noqa: F401
)

from selecta.business import orgs
from selecta.business.people import routes as people_routes
from selecta.flags.rules import RulesCache
from selecta.identity.schema import workspace_members
from selecta.identity.tokens import Claims
from selecta.persistence import transaction
from selecta.playback.schema import devices


def _token(response) -> str:
    return response.json()["accept_url"].split("#", 1)[1]


# -- invitations ------------------------------------------------------------------------------


def test_owner_invites_and_the_invited_person_joins(client_for, world, sqlite_engine, outbox):
    owner = client_for()
    made = owner.post("/api/business/invitations", json={
        "email": EMAILS[SAM], "role": "staff", "venue_ids": [world["camden"]]})
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["emailed"] is True
    assert body["accept_url"].startswith("https://app.test/business/join#")
    [mail] = outbox.sent
    assert mail.to == EMAILS[SAM]
    assert mail.subject == "Join The Crown Group on SelectaDJ"
    assert body["accept_url"] in mail.text and "Camden" in mail.text
    assert mail.idempotency_key == f"business_invitation:{body['invitation']['id']}"
    assert body["invitation"]["expires_at"] - body["invitation"]["created_at"] == 7 * 24 * 3600

    listed = owner.get("/api/business/people").json()
    assert [i["email"] for i in listed["invitations"]] == [EMAILS[SAM]]
    assert listed["seats"] == {"included": 6, "paid": 0, "held": 1}

    joined = client_for(SAM, world["personal"]).post(
        "/api/business/invitations/accept", json={"token": _token(made)})
    assert joined.status_code == 200, joined.text
    assert joined.json()["org_id"] == world["crown"]

    people = owner.get("/api/business/people").json()
    sam = next(p for p in people["people"] if p["id"] == SAM)
    assert sam["role"] == "staff" and sam["venue_ids"] == [world["camden"]]
    assert people["invitations"] == []
    with transaction(sqlite_engine, world["crown"]) as conn:
        assert conn.execute(sa.select(workspace_members.c.role).where(
            workspace_members.c.workspace_id == world["crown"],
            workspace_members.c.user_id == SAM)).scalar() == "business_member"


def test_a_different_email_cannot_accept(client_for, world):
    made = client_for().post("/api/business/invitations", json={
        "email": EMAILS[SAM], "role": "viewer", "venue_ids": None})
    refused = client_for(ALEX).post("/api/business/invitations/accept",
                                    json={"token": _token(made)})
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "wrong_email"


def test_an_expired_invitation_is_refused(client_for, world, clock):
    made = client_for().post("/api/business/invitations", json={
        "email": EMAILS[SAM], "role": "viewer", "venue_ids": None})
    clock.advance(7 * 24 * 3600 + 1)
    refused = client_for(SAM).post("/api/business/invitations/accept",
                                   json={"token": _token(made)})
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "expired"


def test_resending_replaces_the_old_link(client_for, world):
    owner = client_for()
    first = owner.post("/api/business/invitations", json={
        "email": EMAILS[SAM], "role": "staff", "venue_ids": [world["camden"]]})
    second = owner.post("/api/business/invitations", json={
        "email": EMAILS[SAM], "role": "staff", "venue_ids": [world["camden"]]})
    assert len(owner.get("/api/business/people").json()["invitations"]) == 1
    sam = client_for(SAM)
    assert sam.post("/api/business/invitations/accept",
                    json={"token": _token(first)}).status_code == 404
    assert sam.post("/api/business/invitations/accept",
                    json={"token": _token(second)}).status_code == 200


def test_revoking_withdraws_the_link(client_for, world):
    owner = client_for()
    made = owner.post("/api/business/invitations", json={
        "email": EMAILS[SAM], "role": "staff", "venue_ids": [world["camden"]]})
    invitation = made.json()["invitation"]["id"]
    assert owner.post(f"/api/business/invitations/{invitation}/revoke").status_code == 200
    assert client_for(SAM).post("/api/business/invitations/accept",
                                json={"token": _token(made)}).status_code == 404


def test_ownership_is_never_given_by_invitation(client_for):
    refused = client_for().post("/api/business/invitations", json={
        "email": EMAILS[SAM], "role": "owner", "venue_ids": None})
    assert refused.status_code == 422


def test_a_manager_invites_staff_at_their_venue_only(client_for, world, sqlite_engine):
    _join(sqlite_engine, world["crown"], ALEX, venue_roles={world["camden"]: "venue_manager"})
    manager = client_for(ALEX)
    ok = manager.post("/api/business/invitations", json={
        "email": EMAILS[SAM], "role": "staff", "venue_ids": [world["camden"]]})
    assert ok.status_code == 201
    other_venue = manager.post("/api/business/invitations", json={
        "email": "x@example.test", "role": "staff", "venue_ids": [world["soho"]]})
    assert other_venue.status_code == 404
    too_broad = manager.post("/api/business/invitations", json={
        "email": "y@example.test", "role": "venue_manager", "venue_ids": [world["camden"]]})
    assert too_broad.status_code == 403
    admin = manager.post("/api/business/invitations", json={
        "email": "z@example.test", "role": "admin", "venue_ids": None})
    assert admin.status_code == 403
    another_org = manager.post("/api/business/invitations", json={
        "email": "q@example.test", "role": "staff", "venue_ids": [world["quay"]]})
    assert another_org.status_code == 404


def test_staff_manage_nobody(client_for, world, sqlite_engine):
    _join(sqlite_engine, world["crown"], SAM, venue_roles={world["camden"]: "staff"})
    staff = client_for(SAM)
    assert staff.get("/api/business/people").status_code == 403
    assert staff.post("/api/business/invitations", json={
        "email": "x@example.test", "role": "staff",
        "venue_ids": [world["camden"]]}).status_code == 403
    assert staff.delete(f"/api/business/people/{OWNER}").status_code in (403, 409)


def test_no_free_seat_refuses_a_staff_invitation(client_for, world):
    owner = client_for()
    for n in range(6):
        assert owner.post("/api/business/invitations", json={
            "email": f"p{n}@example.test", "role": "staff",
            "venue_ids": [world["camden"]]}).status_code == 201
    full = owner.post("/api/business/invitations", json={
        "email": "late@example.test", "role": "staff", "venue_ids": [world["camden"]]})
    assert full.status_code == 409
    assert full.json()["detail"]["code"] == "no_free_seat"
    viewer = owner.post("/api/business/invitations", json={
        "email": "watch@example.test", "role": "viewer", "venue_ids": None})
    assert viewer.status_code == 201  # viewers use no seat


def test_accepting_needs_business_roles_on_for_that_organisation(client_for, world, flags_on):
    made = client_for().post("/api/business/invitations", json={
        "email": EMAILS[SAM], "role": "viewer", "venue_ids": None})
    flags_on["business.roles"] = False
    refused = client_for(SAM).post("/api/business/invitations/accept",
                                   json={"token": _token(made)})
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "flag_off"


# -- offboarding ------------------------------------------------------------------------------


def test_removing_someone_signs_them_out_and_keeps_kiosks(client_for, world, sqlite_engine, clock):
    check_removing_someone_signs_them_out_and_keeps_kiosks(client_for, world, sqlite_engine, clock)


def test_the_last_owner_cannot_be_removed(client_for, world, sqlite_engine):
    check_the_last_owner_cannot_be_removed(client_for, world, sqlite_engine)


def test_another_organisations_people_stay_hidden(client_for, world):
    assert client_for().delete(f"/api/business/people/{OTHER}").status_code == 404
    outsider = client_for(OTHER, world["crown"])
    assert outsider.get("/api/business/people").status_code == 404


# -- overview, details and setup --------------------------------------------------------------


def test_overview_names_role_scope_and_flags(client_for, world, sqlite_engine, flags_on):
    owner = client_for().get(f"/api/business/orgs/{world['crown']}/overview")
    assert owner.status_code == 200, owner.text
    org = owner.json()["org"]
    assert org["role"] == "owner" and org["venue_scope"] is None
    assert org["workspace_id"] == world["crown"]
    assert org["features"]["business.roles"] is True
    assert org["features"]["business.console"] is False
    names = sorted(v["name"] for v in owner.json()["venues"])
    assert names == ["Camden", "Soho"]
    camden = next(v for v in owner.json()["venues"] if v["name"] == "Camden")
    assert camden["zones"][0]["state"] in {"closed", "not_paired", "silent"}

    _join(sqlite_engine, world["crown"], SAM, venue_roles={world["camden"]: "staff"})
    staff = client_for(SAM).get(f"/api/business/orgs/{world['crown']}/overview").json()
    assert staff["org"]["role"] == "staff"
    assert staff["org"]["venue_scope"] == [world["camden"]]
    assert [v["name"] for v in staff["venues"]] == ["Camden"]

    flags_on["business.roles"] = False
    off = client_for().get(f"/api/business/orgs/{world['crown']}/overview").json()
    assert off["org"]["features"]["business.roles"] is False


def test_overview_of_another_organisation_is_404(client_for, world):
    response = client_for().get(f"/api/business/orgs/{world['other']}/overview")
    assert response.status_code == 404


def test_setup_and_details_save_and_come_back(client_for, world):
    owner = client_for()
    saved = owner.put(f"/api/business/orgs/{world['crown']}/setup",
                      json={"done": ["business", "venue"], "skipped": [], "current": "hours",
                            "venue_id": world["camden"]})
    assert saved.status_code == 200, saved.text
    details = owner.patch(f"/api/business/orgs/{world['crown']}",
                          json={"name": "Crown Pubs", "country": "gb",
                                "billing_email": "accounts@example.test"})
    assert details.status_code == 200, details.text
    org = owner.get(f"/api/business/orgs/{world['crown']}/overview").json()["org"]
    assert org["name"] == "Crown Pubs" and org["country"] == "GB"
    assert org["setup"]["current"] == "hours"
    assert org["setup"]["done"] == ["business", "venue"]


def test_staff_cannot_change_setup_or_details(client_for, world, sqlite_engine):
    _join(sqlite_engine, world["crown"], SAM, venue_roles={world["camden"]: "staff"})
    staff = client_for(SAM)
    assert staff.put(f"/api/business/orgs/{world['crown']}/setup",
                     json={"current": "hours"}).status_code == 403
    assert staff.patch(f"/api/business/orgs/{world['crown']}",
                       json={"name": "Mine"}).status_code == 403


# -- staff PIN --------------------------------------------------------------------------------


def test_pin_names_the_person_and_locks_after_five_wrong_tries(client_for, world, sqlite_engine):
    check_pin_names_the_person_and_locks_after_five_wrong_tries(client_for, world, sqlite_engine)


def test_without_a_mail_sender_the_link_is_still_given(sqlite_engine, world, flags_on):
    app = FastAPI()
    people_routes.install_routes(
        app, engine=sqlite_engine,
        current_claims=lambda: Claims(subject=OWNER, issued_at=0.0, expires_at=9e12),
        principal_for=lambda _e, _c, header: _Principal(
            _Workspace(header or world["crown"]), _User(OWNER, EMAILS[OWNER])),
        rules=RulesCache(sqlite_engine), site_url="https://app.test", sender=None,
        flag_on=lambda _conn, _found, flag: flags_on.get(flag, False),
    )
    made = TestClient(app, headers={"X-Workspace-ID": world["crown"]}).post(
        "/api/business/invitations",
        json={"email": EMAILS[SAM], "role": "viewer", "venue_ids": None})
    assert made.status_code == 201
    assert made.json()["emailed"] is False
    assert made.json()["accept_url"].startswith("https://app.test/business/join#")


def test_a_verified_sso_domain_lets_another_address_join(client_for, world, sqlite_engine):
    made = client_for().post("/api/business/invitations", json={
        "email": "sam@elsewhere.test", "role": "viewer", "venue_ids": None})
    _sso(sqlite_engine, world["crown"], verified=True)
    joined = client_for(ALEX).post("/api/business/invitations/accept",
                                   json={"token": _token(made)})
    assert joined.status_code == 200, joined.text


def test_an_unverified_domain_does_not_let_another_address_join(client_for, world,
                                                                sqlite_engine):
    made = client_for().post("/api/business/invitations", json={
        "email": "sam@elsewhere.test", "role": "viewer", "venue_ids": None})
    _sso(sqlite_engine, world["crown"], verified=False)
    refused = client_for(ALEX).post("/api/business/invitations/accept",
                                    json={"token": _token(made)})
    assert refused.status_code == 403


def test_owners_buy_paid_seats_only_with_business_billing_on(client_for, world, flags_on,
                                                            sqlite_engine):
    owner = client_for()
    assert owner.put("/api/business/seats", json={"paid_seats": 2}).status_code == 403
    flags_on["business.billing"] = True
    bought = owner.put("/api/business/seats", json={"paid_seats": 2})
    assert bought.status_code == 200, bought.text
    assert bought.json() == {"included": 6, "paid": 2, "held": 0}
    _join(sqlite_engine, world["crown"], SAM, venue_roles={world["camden"]: "venue_manager"})
    assert client_for(SAM).put("/api/business/seats", json={"paid_seats": 5}).status_code == 403
    from selecta.business import billing
    from selecta.business.commercial_facts import SqlFacts

    with transaction(sqlite_engine, world["crown"]) as conn:
        facts = SqlFacts().organisation(conn, world["crown"])
    assert facts.paid_seats == 2
    assert billing.quantities_for(facts)["business_extra_seat"] == 2


def test_paid_seats_cannot_drop_below_the_seats_in_use(client_for, world, flags_on):
    flags_on["business.billing"] = True
    owner = client_for()
    owner.put("/api/business/seats", json={"paid_seats": 1})
    for n in range(7):
        assert owner.post("/api/business/invitations", json={
            "email": f"p{n}@example.test", "role": "staff",
            "venue_ids": [world["camden"]]}).status_code == 201
    refused = owner.put("/api/business/seats", json={"paid_seats": 0})
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "seats_in_use"


def test_overview_reads_billing_activity_and_kiosks(client_for, world, sqlite_engine, clock):
    from selecta.business.access import audit
    from selecta.business.commercial_schema import biz_subscriptions

    crown = world["crown"]
    plain = client_for().get(f"/api/business/orgs/{crown}/overview").json()
    assert plain["org"]["billing"]["plan"] == "none"
    assert plain["org"]["billing"]["status"] == "ok"
    with transaction(sqlite_engine, crown) as conn:
        conn.execute(biz_subscriptions.insert().values(
            id="sub-1", workspace_id=crown, organisation_id=crown,
            stripe_subscription_id="sub_123", currency="eur", interval="year", status="past_due",
            past_due_since=clock.now - 3600, grace_ends_at=clock.now + 86_400, quantities={},
            raw={}, created_at=1, updated_at=1))
        audit.activity(conn, None, "control", "Skipped a song", organisation_id=crown,
                       workspace_id=crown, venue_id=world["camden"], now=clock.now - 10)
        conn.execute(devices.insert().values(
            id="kiosk-1", workspace_id=crown, user_id=None, principal="kiosk",
            zone_id=world["bar"], name="Bar player", kind="desktop", capabilities={},
            created_at=1, last_seen_at=clock.now - 5))
    answer = client_for().get(f"/api/business/orgs/{crown}/overview").json()
    billing = answer["org"]["billing"]
    assert billing["plan"] == "business_annual" and billing["currency"] == "EUR"
    assert billing["status"] == "grace" and billing["grace_ends_at"] == clock.now + 86_400
    assert [line["words"] for line in answer["activity"]] == ["Skipped a song"]
    assert [(d["id"], d["kind"], d["online"]) for d in answer["devices"]] == [
        ("kiosk-1", "kiosk", True)]




def test_directory_sync_deactivation_offboards_the_member(world, sqlite_engine):
    check_directory_sync_deactivation_offboards_the_member(world, sqlite_engine)


def test_a_deleted_directory_user_is_offboarded_by_email(world, sqlite_engine):
    from selecta.business.people import directory_sync

    crown = world["crown"]
    _sso(sqlite_engine, crown, verified=True)
    _join(sqlite_engine, crown, SAM, venue_roles={world["camden"]: "staff"})
    directory_sync.handle(sqlite_engine, _Directory({}), "dsync.user.deleted", {
        "id": "dir_user_sam", "directory_id": "directory_1", "emails": [{"value": EMAILS[SAM]}]})
    with transaction(sqlite_engine, crown) as conn:
        assert not orgs.is_member(conn, crown, SAM)
    # A directory that is not this organisation's touches nothing.
    _join(sqlite_engine, crown, ALEX, venue_roles={world["camden"]: "staff"})
    directory_sync.handle(sqlite_engine, _Directory({}), "dsync.user.deleted", {
        "id": "dir_user_alex", "directory_id": "directory_other",
        "emails": [{"value": EMAILS[ALEX]}]})
    with transaction(sqlite_engine, crown) as conn:
        assert orgs.is_member(conn, crown, ALEX)
