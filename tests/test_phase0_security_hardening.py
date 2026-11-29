"""Regression tests for Phase 0B security and compliance hardening (C1-C3, H1-H3)."""

from __future__ import annotations

from dataclasses import dataclass

from cloud_helpers import GOOD_TOKEN, make_cloud_app
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from selecta.admin import guard as admin_guard
from selecta.business import billing_checkout_routes, controls_wiring
from selecta.business.content import playback_gate
from selecta.business.rooms import api as business_rooms_api
from selecta.observability.cohorts import CohortCache
from selecta.playback.zones import SqlZones, ZoneInfo


def test_cohort_cache_never_stores_raw_bearer_token():
    cache = CohortCache()
    secret = "Bearer eyJhbGciOiJSUzI1NiJ9.super-secret-payload.sig"
    cache.put((secret, "ws-1"), "browser_first")
    assert cache.get((secret, "ws-1")) == "browser_first"
    for stored_auth, stored_ws in cache._kept:
        assert secret not in stored_auth
        assert "super-secret-payload" not in stored_auth
        assert stored_ws == "ws-1"


def test_admin_guard_allows_business_webhook_in_read_only_and_pauses_business_and_lucy_billing():
    @dataclass
    class State:
        read_only: bool = False
        uploads_paused: bool = False
        billing_safe_mode: bool = False

    # Read-only must NOT reject signed Business Stripe webhooks.
    assert admin_guard.refusal_for(
        State(read_only=True), "POST", "/api/business/billing/stripe-webhook"
    ) is None

    # Billing safe mode must pause personal, Lucy-pack, and Business billing mutations.
    for path in (
        "/api/billing/checkout",
        "/api/billing/portal",
        "/api/billing/lucy-packs/checkout",
        "/api/billing/lucy-packs/confirm",
        "/api/business/billing/checkout",
        "/api/business/billing/checkout/complete",
        "/api/business/billing/downgrade",
    ):
        refused = admin_guard.refusal_for(State(billing_safe_mode=True), "POST", path)
        assert refused is not None and refused.status_code == 503, path


def test_business_stripe_webhook_rejects_oversized_body(monkeypatch, tmp_path):
    import sqlalchemy as sa

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'biz.db'}")
    app = FastAPI()

    class DummyFacts:
        def organisation(self, conn, org_id):
            return None

    monkeypatch.setenv(billing_checkout_routes.SECRET_ENV, "whsec_test_secret")
    billing_checkout_routes.install_routes(
        app,
        engine=engine,
        current_claims=lambda req: None,
        owner=lambda *a, **k: None,
        stripe=lambda: None,
        facts=DummyFacts(),
        allowed_origins=(),
    )
    client = TestClient(app)
    huge = b"x" * 1_000_001
    response = client.post(
        "/api/business/billing/stripe-webhook",
        content=huge,
        headers={"stripe-signature": "t=1,v1=deadbeef"},
    )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "webhook_too_large"


def test_business_rooms_staff_authenticates_before_zone_lookup(tmp_path):
    import sqlalchemy as sa

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'rooms.db'}")
    app = FastAPI()
    looked_up: list[str] = []

    class TrackingDirectory:
        def zone(self, conn, zone_id: str):
            looked_up.append(zone_id)
            return None

        def venue(self, conn, venue_id: str):
            looked_up.append(venue_id)
            return None

    def unauth_claims(request):
        raise HTTPException(status_code=401, detail={"code": "missing_token"})

    business_rooms_api.install_routes(
        app,
        engine=engine,
        current_claims=unauth_claims,
        directory=TrackingDirectory(),
        pepper=b"0123456789abcdef",
        flag_on=lambda _flag: True,
    )
    client = TestClient(app)
    response = client.get("/api/zones/does-not-exist/requests")
    assert response.status_code == 401
    assert looked_up == []


def test_controls_wiring_forwards_allowed_origins_to_venue_guest_routes(tmp_path):
    import sqlalchemy as sa

    from selecta import flags

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'csrf.db'}")
    app = FastAPI()

    class EmptyDir:
        def zone(self, conn, zone_id: str):
            return None

        def venue(self, conn, venue_id: str):
            return None

    controls_wiring.install(
        app,
        engine=engine,
        current_claims=lambda req: None,
        principal_for=lambda *a, **k: None,
        directory=EmptyDir(),
        pepper=b"0123456789abcdef",
        allowed_origins=("https://app.selectadj.com",),
    )
    client = TestClient(app)
    with flags.bound({"business.rooms": True}):
        response = client.post(
            "/api/venue-rooms/ABC123/join",
            headers={"Origin": "https://evil.example"},
        )
    assert response.status_code == 403


def test_compliance_gates_fail_closed_on_runtime_errors(monkeypatch, tmp_path):
    import sqlalchemy as sa

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'gate.db'}")
    monkeypatch.setattr("selecta.business.content.gate.on", lambda _f: True)

    class BrokenDir:
        def zone(self, conn, zone_id: str):
            raise RuntimeError("connection pool exhausted")

    monkeypatch.setattr("selecta.business.access.directory.SqlDirectory", lambda: BrokenDir())
    with engine.connect() as conn:
        refusal = playback_gate.refused_in_programme(conn, "ws-1", "zone-1", [1], 1_700_000_000.0)
        assert refusal is not None

        zone = ZoneInfo(
            id="zone-1", workspace_id="ws-1", venue_id="v-1", name="Main", time_zone="UTC"
        )
        monkeypatch.setattr(
            "selecta.business.zone_clock.compute",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db timeout")),
        )
        assert SqlZones().is_open(conn, zone, 1_700_000_000.0) is False

        monkeypatch.setattr(
            "selecta.business.controls_wiring.zone_volume_cap",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db timeout")),
        )
        assert SqlZones().volume_cap(conn, zone, 1_700_000_000.0) == 0


def test_bogus_workspace_header_cannot_bypass_account_feature_flag_middleware(tmp_path):
    from selecta.identity import accounts
    from selecta.persistence import transaction

    app, engine, verifier = make_cloud_app(tmp_path)
    try:
        with transaction(engine) as conn:
            accounts.provision(conn, verifier.claims, age_confirmed=True)
        client = TestClient(app)
        # Sending a bogus X-Workspace-ID to a flag-gated route must return 404 workspace_not_found
        # immediately rather than swallowing 404 and bypassing cloud_gate.require.
        response = client.get(
            "/api/uploads",
            headers={
                "Authorization": f"Bearer {GOOD_TOKEN}",
                "X-Workspace-ID": "ws-does-not-exist",
            },
        )
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "workspace_not_found"
    finally:
        engine.dispose()
