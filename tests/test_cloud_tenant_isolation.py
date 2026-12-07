"""Tenant isolation: one account can never read, change or learn about another account's data.

Two people sign up. Alice owns an upload, an asset, a derived file and some events. Bob then
tries every cloud route that can reach a workspace's data, two ways:

- with Alice's workspace named in `X-Workspace-ID`, which must be refused as "no such workspace"
  before anything is read or stored;
- in his own workspace with Alice's ids, which must get exactly the answer a made-up id gets,
  so a refusal never reveals that something exists.

After all that, every row of Alice's is unchanged and the object store was never asked about her
files on Bob's behalf. `test_every_cloud_route_is_classified` makes each new route join this
matrix (or be named as public or as acting only on the caller) before it can ship.
"""

from __future__ import annotations

import dataclasses
import time

import pytest
from fastapi.routing import APIRoute
from support.cloud_tenant_isolation import (
    ALICE,
    BOB,
    BOB_BRIEF,
    CAPABILITY_ONLY,
    SCOPED,
    _auth,
    _rows_of,
    fixture_world,  # noqa: F401
)
from tenant_isolation_staff_routes import STAFF_ONLY

from selecta.persistence import new_id
from selecta.storage.keys import derived_key

# Routes anyone may call: health checks, and webhooks that prove themselves by signature.
PUBLIC = {
    ("GET", "/api/status"),
    # the status banner every signed-in customer sees; it holds nothing private
    ("GET", "/api/status-banner"),
    ("GET", "/api/support-contact"),
    ("GET", "/api/ready"),
    # a browser's report of what the site's CSP would block (cloud.csp_reports): a browser sends
    # it with no sign-in, and the route reads no workspace, user or song row, only counts reports
    ("POST", "/api/csp-report"),
    ("POST", "/api/webhooks/stripe"),
    ("POST", "/api/webhooks/workos"),
    ("POST", "/api/business/billing/stripe-webhook"),
    # A catalogue cover's bytes (ADR-0478): an `<img>` sends no sign-in. The images are
    # account-independent reference data (a release's front cover from the Cover Art Archive,
    # stored once for every workspace in `catalog_art`, keyed by a random id); the route reads
    # no workspace, user or song row, and a hidden or unknown image answers 404.
    ("GET", "/api/catalog/art/{art_id}/{size}"),
    # The plan prices (billing.live_prices): the landing page shows them to a visitor. The
    # route reads no workspace, user or subscription row; tests/test_cloud_live_prices.py
    # checks the answer names nothing but the plans and their amounts.
    ("GET", "/api/billing/prices"),
}
# Routes that act only on the signed-in person, whatever workspace a request names.
SELF_ONLY = {
    ("POST", "/api/onboarding/complete"),
    ("POST", "/api/account/sign-out-everywhere"),
    # a log line and a count about the caller's own page; reads no workspace
    ("POST", "/api/account/problem-report"),
    # asks WorkOS to send the caller's own verification email again; there is no account yet
    ("POST", "/api/account/verification-email"),
    ("DELETE", "/api/account"),
    # ADR-0453 S1: emails REX Technologies sales from the signed-in person; reads no workspace.
    ("POST", "/api/business/pilot-interest"),
    # Staff only: starts the caller's own admin session and never reads a customer workspace.
    ("POST", "/api/admin/session"),
    # The business price list: catalogue figures only, behind business.signups targeting.
    ("GET", "/api/business/pricing"),
}
# Business routes require an organisation workspace and membership, not merely a
# personal library workspace. The dedicated Business tests exercise their tenant
# checks and the flag-guard suite proves they are disabled before rollout.
BUSINESS_SCOPED = {
    ("GET", "/api/business/billing"),
    ("POST", "/api/business/billing/preview"),
    ("PUT", "/api/business/billing/po-number"),
    ("PUT", "/api/business/billing/venues/{venue_id}/cost-centre"),
    ("PUT", "/api/business/billing/collection-method"),
    ("GET", "/api/business/billing/cost-breakdown"),
    ("POST", "/api/business/billing/checkout"),
    ("POST", "/api/business/billing/checkout/complete"),
    ("POST", "/api/business/billing/downgrade"),
    ("POST", "/api/business/billing/venues/{venue_id}/resume"),
    ("GET", "/api/business/billing/transfers"),
    ("POST", "/api/business/billing/transfers"),
    ("POST", "/api/business/billing/transfers/{transfer_id}/accept"),
    ("POST", "/api/business/billing/transfers/{transfer_id}/cancel"),
    ("GET", "/api/business/play-log/export"),
    ("GET", "/api/business/play-log/retention"),
    ("PUT", "/api/business/play-log/retention"),
    ("GET", "/api/business/venues/{venue_id}/licence/state"),
    ("POST", "/api/business/venues/{venue_id}/licence/extend"),
    ("PUT", "/api/business/library/songs/{song_id}/isrc"),
    ("GET", "/api/business/venues/{venue_id}/isrc-coverage"),
    ("GET", "/api/business/venues/{venue_id}/isrc-tracks"),
    ("GET", "/api/business/terms"),
    ("POST", "/api/business/terms/accept"),
    ("GET", "/api/business/uploads/statement"),
    ("POST", "/api/business/uploads/attestation"),
    ("GET", "/api/business/settings/mix-exports"),
    ("PUT", "/api/business/settings/mix-exports"),
    ("GET", "/api/business/orgs"),
    ("POST", "/api/business/orgs"),
    ("GET", "/api/business/orgs/{org_id}"),
    ("GET", "/api/business/venues"),
    ("POST", "/api/business/venues"),
    ("GET", "/api/business/venues/{venue_id}"),
    ("PATCH", "/api/business/venues/{venue_id}"),
    ("POST", "/api/business/venues/{venue_id}/archive"),
    ("GET", "/api/business/venues/{venue_id}/activity"),
    ("GET", "/api/business/zones"),
    ("POST", "/api/business/zones"),
    ("PATCH", "/api/business/zones/{zone_id}"),
    ("POST", "/api/business/zones/{zone_id}/archive"),
    ("GET", "/api/business/crates"),
    ("POST", "/api/business/crates"),
    ("GET", "/api/business/crates/{crate_id}"),
    ("PUT", "/api/business/crates/{crate_id}/songs"),
    ("DELETE", "/api/business/crates/{crate_id}"),
    ("GET", "/api/business/venues/{venue_id}/hours"),
    ("PUT", "/api/business/venues/{venue_id}/hours"),
    ("PUT", "/api/business/venues/{venue_id}/closing-mode"),
    ("POST", "/api/business/venues/{venue_id}/hour-exceptions"),
    ("DELETE", "/api/business/venues/{venue_id}/hour-exceptions/{exception_id}"),
    ("GET", "/api/business/venues/{venue_id}/holiday-suggestions"),
    ("POST", "/api/business/venues/{venue_id}/stay-open-late"),
    ("POST", "/api/business/venues/{venue_id}/close-now"),
    ("POST", "/api/business/venues/{venue_id}/close-now/{override_id}/undo"),
    ("GET", "/api/business/zones/{zone_id}/state"),
    # ADR-0448 usage meters, continuity and always-open: business workspace and membership.
    ("GET", "/api/business/usage"),
    ("GET", "/api/business/slo"),
    ("PUT", "/api/business/always-open"),
    ("GET", "/api/business/zones/{zone_id}/programme"),
    ("PUT", "/api/business/zones/{zone_id}/programme"),
    ("GET", "/api/business/zones/{zone_id}/offline-manifest"),
    ("POST", "/api/business/zones/{zone_id}/commands"),
    ("PUT", "/api/business/zones/{zone_id}/cache-report"),
    ("POST", "/api/kiosk/pair"),
    ("GET", "/api/business/kiosks"),
    ("GET", "/api/business/zone-alerts"),
    ("POST", "/api/business/zone-alerts/{alert_id}/acknowledge"),
    ("DELETE", "/api/devices/{device_id}/kiosk"),
    ("GET", "/api/workspaces"),
    # ADR-0450 content controls: `content/api.py` resolves the caller in the X-Workspace-ID
    # organisation (guard.actor_for) and checks one permission at the venue or zone, whose
    # organisation must match, else 404 (tests/test_business_content_routes.py).
    ("GET", "/api/business/content/rules"),
    ("PUT", "/api/business/content/rules"),
    ("GET", "/api/business/venues/{venue_id}/content/rules"),
    ("PUT", "/api/business/venues/{venue_id}/content/rules"),
    ("GET", "/api/business/content/blocklist"),
    ("POST", "/api/business/content/blocklist"),
    ("DELETE", "/api/business/content/blocklist/{entry_id}"),
    ("POST", "/api/business/zones/{zone_id}/content/overrides"),
    ("DELETE", "/api/business/zones/{zone_id}/content/overrides/{override_id}"),
    ("PUT", "/api/business/content/songs/{song_id}/explicit"),
    # `content/api_tools.py`: the same organisation resolution; zones, songs and batches of
    # another organisation answer 404 (tests/test_business_content_tools.py).
    ("GET", "/api/business/zones/{zone_id}/content/pool"),
    ("GET", "/api/business/zones/{zone_id}/content/snapshot"),
    ("GET", "/api/business/content/artist-variants"),
    ("PUT", "/api/business/content/songs/{song_id}/clean-link"),
    ("GET", "/api/business/content/songs/{song_id}"),
    ("POST", "/api/business/content/bulk/preview"),
    ("POST", "/api/business/content/bulk/apply"),
    ("POST", "/api/business/content/bulk/{batch_id}/undo"),
    ("POST", "/api/business/content/import/preview"),
    ("POST", "/api/business/content/import/apply"),
    ("GET", "/api/business/content/worth-checking"),
    # ADR-0451 Rooms for Business staff routes: `rooms/api.py` finds the zone or venue, resolves
    # the caller in that zone's organisation (a member, or a kiosk or tablet token) and checks
    # one permission there with guard.require, so another organisation's zone answers 404
    # (the service is tested in tests/test_business_rooms_*.py; no route-level test yet).
    ("GET", "/api/zones/{zone_id}/requests"),
    ("GET", "/api/zones/{zone_id}/requests/next"),
    ("POST", "/api/zones/{zone_id}/requests/{request_id}/played"),
    ("POST", "/api/zones/{zone_id}/requests/{request_id}/approve"),
    ("POST", "/api/zones/{zone_id}/requests/{request_id}/pass"),
    ("GET", "/api/zones/{zone_id}/room"),
    ("PATCH", "/api/zones/{zone_id}/room"),
    ("POST", "/api/zones/{zone_id}/room/rotate"),
    ("GET", "/api/venues/{venue_id}/room-print"),
    ("GET", "/api/zones/{zone_id}/room/screen-code"),
    ("POST", "/api/zones/{zone_id}/room/guests/{guest_id}/remove"),
    ("POST", "/api/zones/{zone_id}/room/guests/{guest_id}/ban"),
    ("POST", "/api/zones/{zone_id}/room/pause"),
    ("POST", "/api/zones/{zone_id}/room/resume"),
    # ADR-0488: the zone's shared features; tests/test_business_rooms_social.py holds the rules
    ("GET", "/api/zones/{zone_id}/room/social"), ("PATCH", "/api/zones/{zone_id}/room/social"),
    ("POST", "/api/zones/{zone_id}/room/rounds"),
    ("POST", "/api/zones/{zone_id}/room/rounds/{round_id}/cancel"),
    ("GET", "/api/zones/{zone_id}/room/recap"),
    ("POST", "/api/zones/{zone_id}/room/displays"),
    ("DELETE", "/api/zones/{zone_id}/room/displays/{display_id}"),
    ("DELETE", "/api/zones/{zone_id}/requests/{request_id}/dedication"),
    ("POST", "/api/zones/{zone_id}/venue-network"),
    # ADR-0452/0453: people, invitations, overview and setup; every one resolves the caller in
    # the named organisation (guard.actor_for) and its venues by scope, 404 otherwise
    # (tests/test_business_people_routes.py proves another organisation's ids answer 404).
    ("GET", "/api/business/orgs/{org_id}/overview"),
    ("PATCH", "/api/business/orgs/{org_id}"),
    ("PUT", "/api/business/orgs/{org_id}/setup"),
    ("GET", "/api/business/people"),
    ("DELETE", "/api/business/people/{user_id}"),
    ("PUT", "/api/business/seats"),
    ("POST", "/api/business/library/copy-from-personal"),
    ("POST", "/api/business/invitations"),
    ("POST", "/api/business/invitations/{invitation_id}/revoke"),
    ("POST", "/api/business/invitations/accept"),
    ("POST", "/api/business/venues/{venue_id}/pin"),
    ("POST", "/api/business/schedules/apply"),
    ("GET", "/api/business/library/songs"),
    ("POST", "/api/business/library/explicit"),
    ("PUT", "/api/business/venues/{venue_id}/licence"),
    ("GET", "/api/business/zones/{zone_id}/speaker/horizon"),
    ("POST", "/api/business/zones/{zone_id}/speaker/segment-url"),
}

# The local-media catalogue ships dark (`cloud.local_media` is off in the build), so the build
# guard answers 403 before any workspace check can. Its tenant checks are proved with the flag
# forced on in `test_bf_local_media.py` (Bob cannot read, delete or report availability on
# Alice's songs), the same arrangement the Business routes have.
FLAG_DARK = {
    ("POST", "/api/local-media/songs"),
    ("GET", "/api/local-media/songs"),
    ("GET", "/api/local-media/songs/{song_id}"),
    ("DELETE", "/api/local-media/songs/{song_id}"),
    ("POST", "/api/local-media/availability"),
    # Never play on a batch of catalogue songs; Bob cannot touch Alice's songs
    # (`test_bf_local_media_never.py`).
    ("POST", "/api/local-media/songs/never"),
    # Portable recipes ride the same flag; Bob cannot list, read or edit Alice's recipes
    # (`test_bf_local_recipes.py`).
    ("GET", "/api/local-media/recipes"),
    ("POST", "/api/local-media/recipes"),
    ("GET", "/api/local-media/recipes/{mix_id}"),
    ("POST", "/api/local-media/recipes/{mix_id}/revisions"),
    ("POST", "/api/local-media/recipes/{mix_id}/duplicate"),
    ("DELETE", "/api/local-media/recipes/{mix_id}"),
    # The account's current mix (ADR-0475 R8) is one row keyed by the caller's workspace
    # (`test_bf_current_mix.py`).
    ("GET", "/api/local-media/current"),
    ("PUT", "/api/local-media/current"),
    # Word connections between catalogue songs ride `discover.word_links`, dark in Cloud while
    # `lyrics.display` is (SC-0406-03); every query is scoped to the caller's workspace.
    ("GET", "/api/local-media/links"),
    # The Labs opening for browser-first Cloud ships dark (`cloud.local_first_labs` off); its
    # routes act only on the caller's own user id and workspace (`test_bf_local_first_labs.py`).
    ("POST", "/api/account/labs/local-first/join"),
    ("POST", "/api/account/labs/local-first/feedback"),
    # Billing v3 / add-ons / party pass / purchase celebration ship dark until Stripe prices exist.
    ("GET", "/api/billing/receipt"),
    ("GET", "/api/billing/storage-addon"),
    ("PUT", "/api/billing/storage-addon"),
    ("DELETE", "/api/billing/storage-addon"),
    ("GET", "/api/billing/party-pass"),
    ("POST", "/api/billing/party-pass/checkout"),
}

# The scoped routes that name one resource. In his own workspace, Bob asking for Alice's
# resource must get the same answer as asking for one that doesn't exist.
BY_ID = sorted(key for key in SCOPED if "{session_id}" in key[1] or "{asset_id}" in key[1])


def _call(client, method, path, ids, headers, body):
    return client.request(method, path.format(**ids), headers=headers, json=body)


def _body(world, key):
    if key == ("POST", "/api/storage/derived-playback-url"):
        return {"key": world["derived"], "ttl": 60}
    return SCOPED[key]


def test_every_cloud_route_is_classified(world):
    routes = {
        (method, route.path)
        for route in world["client"].app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api")
        for method in route.methods - {"HEAD"}
    }
    classified = (
        PUBLIC | CAPABILITY_ONLY | SELF_ONLY | STAFF_ONLY | BUSINESS_SCOPED | FLAG_DARK
        | set(SCOPED)
    )
    assert routes - classified == set(), "new routes must join the tenant isolation matrix"
    assert classified - routes == set(), "the matrix names routes that no longer exist"


def test_alice_can_reach_everything_bob_is_refused(world):
    """The positive control: the fixtures are real, so Bob's refusals mean isolation."""
    client, ids = world["client"], world["ids"]
    assert client.get(f"/api/uploads/{ids['session_id']}", headers=_auth(ALICE)).status_code == 200
    assert client.get(f"/api/assets/{ids['asset_id']}", headers=_auth(ALICE)).status_code == 200
    url = client.get(f"/api/assets/{ids['asset_id']}/playback-url", headers=_auth(ALICE))
    assert url.status_code == 200, url.text
    derived = client.post(
        "/api/storage/derived-playback-url",
        headers=_auth(ALICE),
        json={"key": world["derived"], "ttl": 60},
    )
    assert derived.status_code == 200, derived.text


@pytest.mark.parametrize("route", sorted(SCOPED), ids=" ".join)
def test_naming_another_workspace_is_refused_before_anything_happens(world, route):
    method, path = route
    before = _rows_of(world["engine"], world["alice_ws"])
    world["objects"].touched.clear()

    answer = _call(
        world["client"],
        method,
        path,
        world["ids"],
        _auth(BOB, world["alice_ws"]),
        _body(world, route),
    )

    assert answer.status_code == 404, answer.text
    assert answer.json()["detail"]["code"] == "workspace_not_found"
    assert _rows_of(world["engine"], world["alice_ws"]) == before
    assert world["objects"].touched == []


@pytest.mark.parametrize("route", BY_ID, ids=" ".join)
def test_another_accounts_resource_looks_exactly_like_a_missing_one(world, route):
    method, path = route
    client = world["client"]
    before = _rows_of(world["engine"], world["alice_ws"])
    world["objects"].touched.clear()
    body = _body(world, route)

    theirs = _call(client, method, path, world["ids"], _auth(BOB), body)
    made_up = {name: new_id() for name in world["ids"]}
    missing = _call(client, method, path, made_up, _auth(BOB), body)

    assert theirs.status_code == 404, theirs.text
    assert (theirs.status_code, theirs.json()) == (missing.status_code, missing.json())
    assert _rows_of(world["engine"], world["alice_ws"]) == before
    assert not set(world["objects"].touched) & world["alice_keys"]


def test_another_accounts_derived_file_looks_exactly_like_a_missing_one(world):
    client = world["client"]
    theirs = client.post(
        "/api/storage/derived-playback-url",
        headers=_auth(BOB),
        json={"key": world["derived"], "ttl": 60},
    )
    made_up = derived_key(world["alice_ws"], "playback", "b" * 64, new_id(), "proxy.flac")
    missing = client.post(
        "/api/storage/derived-playback-url", headers=_auth(BOB), json={"key": made_up, "ttl": 60}
    )
    assert theirs.status_code == 404
    assert theirs.json() == missing.json()
    assert world["derived"] not in world["objects"].touched


def test_lists_show_only_your_own_things(world):
    client = world["client"]
    uploads = client.get("/api/uploads", headers=_auth(BOB)).json()
    library = client.get("/api/assets", headers=_auth(BOB)).json()
    assert world["ids"]["session_id"] not in repr(uploads)
    assert library["assets"] == []
    alice = client.get("/api/assets", headers=_auth(ALICE)).json()
    assert [item["id"] for item in alice["assets"]] == [world["ids"]["asset_id"]]


def test_the_event_stream_carries_only_your_own_events(world):
    # Start the brief token's clock now: the fixture can take longer than its life on a busy
    # machine, and an already expired stream ends before sending anything.
    people = world["client"].app.state.token_verifier
    people.claims[BOB_BRIEF] = dataclasses.replace(
        people.claims[BOB_BRIEF], expires_at=time.time() + 1.5
    )
    answer = world["client"].get("/api/events", headers=_auth(BOB_BRIEF))
    assert answer.status_code == 200
    assert "bob.own" in answer.text
    assert "alice.secret" not in answer.text


def test_signing_out_everywhere_touches_only_your_own_sessions(world):
    client = world["client"]
    out = client.post("/api/account/sign-out-everywhere", headers=_auth(BOB, world["alice_ws"]))
    assert out.status_code == 200, out.text
    assert client.get("/api/account", headers=_auth(ALICE)).status_code == 200
    assert client.get("/api/account", headers=_auth(BOB)).status_code == 401


def test_deleting_your_account_never_deletes_anyone_elses(world):
    before = _rows_of(world["engine"], world["alice_ws"])
    gone = world["client"].delete("/api/account", headers=_auth(BOB, world["alice_ws"]))
    assert gone.status_code == 202, gone.text
    alice = world["client"].get("/api/account", headers=_auth(ALICE))
    assert alice.status_code == 200
    assert alice.json()["workspace"]["id"] == world["alice_ws"]
    assert _rows_of(world["engine"], world["alice_ws"]) == before


def test_onboarding_twice_never_joins_another_workspace(world):
    again = world["client"].post(
        "/api/onboarding/complete",
        headers=_auth(BOB, world["alice_ws"]),
        json={"age_confirmed": True},
    )
    assert again.status_code in {200, 201}, again.text
    assert again.json()["workspace_id"] == world["bob_ws"]
