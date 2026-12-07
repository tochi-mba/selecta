"""Helpers that test_cloud_tenant_isolation.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import hashlib
import time

import pytest
import sqlalchemy as sa
from cloud_helpers import cloud_settings, grant_hosted_media
from fastapi.testclient import TestClient
from tenant_isolation_brain_routes import BRAIN_SCOPED
from tenant_isolation_taste_routes import TASTE_SCOPED

from selecta.api_cloud import create_cloud_app
from selecta.identity.tokens import BadSignature, Claims
from selecta.persistence import db_now, make_engine, metadata, migrate, new_id, transaction
from selecta.storage import api as storage_api
from selecta.storage import personal_rights
from selecta.storage.keys import derived_key, original_key
from selecta.storage.objects import ObjectHead
from selecta.storage.schema import assets
from selecta.work.schema import outbox_events

ALICE, BOB, BOB_BRIEF = "alice-token", "bob-token", "bob-brief-token"


CONSENT = "terms-2026-11"


# Anonymous routes are isolated by an unguessable guest/display capability cookie rather than a
# signed-in workspace. Their own API suite proves a cookie for one room cannot address another.
CAPABILITY_ONLY = {
    ("POST", "/api/guest/join"),
    ("GET", "/api/guest/rooms/{room_id}"),
    ("GET", "/api/guest/rooms/{room_id}/search"),
    ("POST", "/api/guest/rooms/{room_id}/requests"),
    ("POST", "/api/guest/rooms/{room_id}/requests/batch"),
    ("DELETE", "/api/guest/rooms/{room_id}/requests/{request_id}"),
    ("POST", "/api/guest/rooms/{room_id}/requests/{request_id}/vote"),
    ("DELETE", "/api/guest/rooms/{room_id}/requests/{request_id}/vote"),
    ("GET", "/api/guest/rooms/{room_id}/nicknames"),
    ("PUT", "/api/guest/rooms/{room_id}/nickname"),
    ("POST", "/api/guest/rooms/{room_id}/leave"),
    # ADR-0488: what a room does together, behind the same room cookie
    ("GET", "/api/guest/rooms/{room_id}/pulse"), ("GET", "/api/guest/rooms/{room_id}/recap"),
    ("POST", "/api/guest/rooms/{room_id}/reactions"),
    ("DELETE", "/api/guest/rooms/{room_id}/reactions"),
    ("POST", "/api/guest/rooms/{room_id}/vibe"),
    ("POST", "/api/guest/rooms/{room_id}/rounds/{round_id}/vote"),
    ("PUT", "/api/guest/rooms/{room_id}/requests/{request_id}/dedication"),
    ("DELETE", "/api/guest/rooms/{room_id}/requests/{request_id}/dedication"),
    # Rooms for Business guests (ADR-0451): the table card's code plus the guest's HttpOnly cookie
    # scoped to /api/venue-rooms; a wrong code gets a visitor cookie and the lockout, never
    # another room (service rules in tests/test_business_rooms_*.py; no route-level test yet).
    ("POST", "/api/venue-rooms/{code}/join"),
    ("GET", "/api/venue-rooms/{code}/state"),
    ("GET", "/api/venue-rooms/{code}/search"),
    ("POST", "/api/venue-rooms/{code}/requests"),
    ("POST", "/api/venue-rooms/{code}/requests/{request_id}/vote"),
    ("GET", "/api/venue-rooms/{code}/pulse"), ("GET", "/api/venue-rooms/{code}/recap"),
    ("POST", "/api/venue-rooms/{code}/reactions"), ("DELETE", "/api/venue-rooms/{code}/reactions"),
    ("POST", "/api/venue-rooms/{code}/rounds/{round_id}/vote"),
    ("PUT", "/api/venue-rooms/{code}/requests/{request_id}/dedication"),
    ("DELETE", "/api/venue-rooms/{code}/requests/{request_id}/dedication"),
    ("POST", "/api/display/pairings"),
    ("GET", "/api/display/view"),
    ("DELETE", "/api/display/pairing"),
    # Kiosk players (ADR-0445) carry an HttpOnly kiosk token (or, unpaired, a pairing secret)
    # bound to one zone; `test_business_kiosk.py` proves one zone's token cannot reach another.
    ("POST", "/api/kiosk/pairings"),
    ("GET", "/api/kiosk/pairings/status"),
    ("POST", "/api/kiosk/heartbeat"),
    ("POST", "/api/kiosk/health"),
    ("GET", "/api/kiosk/view"),
    ("GET", "/api/kiosk/horizon"),
    ("POST", "/api/kiosk/segment-url"),
    ("POST", "/api/kiosk/resync"),
    ("POST", "/api/kiosk/pin"),
    ("GET", "/api/kiosk/requests/next"),
    ("POST", "/api/kiosk/requests/{request_id}/played"),
    ("GET", "/api/kiosk/screen-code"),
}


# Every route that can reach a workspace's data, with a body valid enough to get past
# validation, so the refusal we see comes from the workspace check and not from a 422.
SCOPED: dict[tuple[str, str], dict | None] = {
    ("GET", "/api/events"): None,
    ("GET", "/api/cloud-mixes"): None,
    ("GET", "/api/cloud-mixes/capabilities"): None,
    ("POST", "/api/cloud-mixes"): {"name": "Tenant check", "asset_ids": []},
    ("GET", "/api/cloud-mixes/{mix_id}"): None,
    ("POST", "/api/cloud-mixes/{mix_id}/revisions"): {
        "base_revision": "0" * 64, "name": "Tenant check",
    },
    ("GET", "/api/account"): None,
    ("GET", "/api/account/labs"): None,
    ("PUT", "/api/account/labs/{flag_id}"): {"enabled": False},
    ("PUT", "/api/account/workspace-name"): {"name": "Tenant check"},
    # a browser's connection episodes, stored with the workspace the request names
    ("POST", "/api/account/connection-report"): {
        "episodes": [{"kind": "unreachable", "lasted_ms": 1000, "ended": "back"}],
    },
    ("GET", "/api/account/music-storage"): None,
    ("PUT", "/api/account/music-storage"): {"mode": "device"},
    ("GET", "/api/account/music-storage/migration"): None,
    ("POST", "/api/account/music-storage/migration/lease"): {
        "mode_revision": 1, "device_id": "dev-tenant",
    },
    ("POST", "/api/account/music-storage/migration/item"): {
        "mode_revision": 1, "song_id": 1, "state": "failed",
    },
    ("GET", "/api/account/labs/local-first"): None,
    ("POST", "/api/account/labs/local-first/leave"): None,
    ("GET", "/api/account/export"): None,
    # The must-have survey (survey/routes.py): the caller's own row in the caller's own
    # workspace; `test_cloud_must_have_survey.py` checks one member never reads another's
    ("GET", "/api/account/survey"): None,
    ("POST", "/api/account/survey"): {"feeling": "very_disappointed"},
    ("POST", "/api/account/survey/dismiss"): None,
    ("GET", "/api/account/lucy"): None,
    ("POST", "/api/lucy-cloud/hooks"): {"kind": "listen.steer", "page": "listen"},
    ("POST", "/api/lucy-cloud/plans/{plan}/rerun"): {},
    # Lucy's action cards (`lucy.actions`): another person's action answers like a made-up one
    # (`test_lucy_cloud_actions.py`)
    ("POST", "/api/lucy-cloud/actions/{action}/accept"): {"idempotency_key": "tenant"},
    ("POST", "/api/lucy-cloud/actions/{action}/decline"): None,
    ("POST", "/api/lucy-cloud/actions/{action}/undo"): {"idempotency_key": "tenant"},
    ("POST", "/api/lucy-cloud/actions/{action}/done"): {"outcome": "applied"},
    # Lucy's conversation in Cloud (ADR-0476): every route names the workspace before anything
    ("GET", "/api/lucy-cloud/status"): None,
    ("PUT", "/api/lucy-cloud/settings"): {"enabled": True},
    ("GET", "/api/lucy-cloud/conversations"): None,
    ("POST", "/api/lucy-cloud/conversations"): {},
    ("GET", "/api/lucy-cloud/conversations/{conversation}"): None,
    ("PATCH", "/api/lucy-cloud/conversations/{conversation}"): {"title": "Tenant check"},
    ("DELETE", "/api/lucy-cloud/conversations/{conversation}"): None,
    ("POST", "/api/lucy-cloud/conversations/{conversation}/turns"): {
        "client_id": "tenant", "text": "hello",
    },
    ("POST", "/api/lucy-cloud/conversations/{conversation}/retry"): {"turn": "tenant"},
    ("POST", "/api/lucy-cloud/conversations/{conversation}/stop"): None,
    ("GET", "/api/lucy-cloud/conversations/{conversation}/events.json"): None,
    ("GET", "/api/lucy-cloud/revisions/{revision}"): None,
    ("GET", "/api/lucy-cloud/revisions/{revision}/diff"): None,
    ("GET", "/api/lucy-cloud/revisions/{revision}/readiness"): None,
    ("POST", "/api/lucy-cloud/revisions/{revision}/edit"): {
        "expected": "tenant", "op": {"op": "remove", "occurrence": "0:1"},
    },
    ("POST", "/api/lucy-cloud/proposals/{proposal}/current"): {"revision": "tenant"},
    ("POST", "/api/lucy-cloud/approvals"): {"revision": "tenant", "hash": "x", "action": "draft"},
    ("POST", "/api/lucy-cloud/commits"): {"token": "tenant", "idempotency_key": "tenant"},
    ("GET", "/api/lucy-cloud/commits/{key}"): None,
    ("GET", "/api/lucy-cloud/memory"): None,
    ("POST", "/api/lucy-cloud/messages/{message}/rating"): {"rating": "up"},
    ("GET", "/api/lucy-cloud/conversations/{conversation}/messages"): None,
    ("PUT", "/api/account/lucy"): {
        "enabled": True,
        "phases": {"chat": True},
        "privacy": {"share_lyrics": False},
    },
    ("POST", "/api/billing/checkout"): {
        "plan": "premium",
        "interval": "month",
        "consent_version": CONSENT,
        "accepted_terms": True,
        "requested_immediate_access": True,
        "acknowledged_cancellation_right": True,
    },
    ("POST", "/api/billing/portal"): {"return_url": "https://app.test/account/billing"},
    ("GET", "/api/billing/lucy-packs"): None,
    ("POST", "/api/billing/lucy-packs/checkout"): {
        "price_id": "price_x", "consent_version": "x", "accepted_terms": True,
        "acknowledged_expiry_and_refunds": True,
    },
    ("POST", "/api/billing/lucy-packs/confirm"): None,
    ("POST", "/api/uploads/plan"): {"files": [{"name": "song.flac", "size": 10}]},
    # the dry run (storage.upload_identity, forced on in `world`) reads only the caller's own
    # songs and storage; `test_cloud_upload_identity.py` checks another account's song id
    ("POST", "/api/uploads/preview"): {
        "files": [{"name": "song.flac", "size": 10, "sha256": "a" * 64, "song_id": 1}]
    },
    # the upload rights statement (cloud.move_to_cloud): read and kept for the caller's own
    # workspace only; `test_cloud_upload_rights.py` checks one workspace's record is not another's
    ("GET", "/api/uploads/rights"): None,
    ("POST", "/api/uploads/rights"): {"version": "2026-11-26", "wording_sha256": "a" * 64},
    ("GET", "/api/uploads"): None,
    ("GET", "/api/uploads/{session_id}"): None,
    ("POST", "/api/uploads/{session_id}/parts"): {"part_numbers": [1]},
    ("POST", "/api/uploads/{session_id}/complete"): None,
    ("DELETE", "/api/uploads/{session_id}"): None,
    # storage.upload_check_worker: the caller's own uploads only, read in its own workspace
    ("POST", "/api/uploads/checks"): {"ids": ["tenant-check"]},
    # storage.clear_uploads_together: the caller's own unfinished uploads only; another's id is
    # skipped as a missing one (`test_cloud_upload_clear.py`)
    ("POST", "/api/uploads/clear"): {"ids": ["tenant-check"]},
    ("GET", "/api/assets"): None,
    ("GET", "/api/assets/{asset_id}"): None,
    ("DELETE", "/api/assets/{asset_id}"): None,
    # removing songs from the cloud library (library.places, forced on in `world`): catalogue
    # ids of the caller's own workspace only; `test_local_media_places.py` names another's song
    ("POST", "/api/assets/remove"): {"song_ids": [1]},
    ("GET", "/api/assets/{asset_id}/playback-url"): None,
    ("POST", "/api/assets/{asset_id}/playback-proxy"): None,
    ("GET", "/api/assets/{asset_id}/playback-proxy"): None,
    ("POST", "/api/storage/derived-playback-url"): None,  # body built per test: Alice's key
    # Hosted processing (cloud.hosted_render): each names the caller's workspace first, and
    # `test_hosted_processing_never_reaches_another_accounts_songs` checks the songs themselves.
    ("GET", "/api/hosted/songs"): None,
    ("POST", "/api/hosted/songs/prepare"): {},
    ("POST", "/api/hosted/songs/{asset_id}/retry"): None,
    # which of an upload's songs are ready to mix (cloud.upload_pipeline): the caller's own only
    ("POST", "/api/hosted/songs/ready"): {"ids": ["tenant-a"]},
    # Covers and details from the web (library.art_lookup, forced on in `world`): each names the
    # caller's workspace first; `test_catalog_never_reaches_another_accounts_songs` checks the
    # songs themselves. The settings are the caller's own, read through the same principal.
    ("POST", "/api/catalog/art"): {"songs": [{"id": 1}]},
    ("GET", "/api/catalog/songs/{song_id}/candidates"): None,
    ("PUT", "/api/catalog/songs/{song_id}/choice"): {"choice": "generated"},
    ("GET", "/api/catalog/settings"): None,
    ("PUT", "/api/catalog/settings"): {"lookups": True},
    ("POST", "/api/hosted/mixes/plan"): {"count": 4},
    ("POST", "/api/hosted/mixes/render"): {"songs": [{"asset_id": "tenant-a"}]},
    # one hand-off by catalogue ids (cloud.studio_seams, forced on in `world`);
    # `test_hosted_seams_route.py` names another account's songs
    ("POST", "/api/hosted/seams"): {"a": 1, "b": 2},
    ("POST", "/api/hosted/mixes/export"): {"songs": [{"asset_id": "tenant-a"}]},
    ("GET", "/api/hosted/exports/{job_id}"): None,
    # cloud.stored_media (open without the hosted grant): only the caller's own exports;
    # `test_stored_exports_list_only_the_callers_own` checks it with Alice's real export
    ("GET", "/api/stored/exports"): None,
    ("POST", "/api/devices"): {"name": "Browser", "kind": "laptop"},
    ("GET", "/api/devices"): None,
    ("PATCH", "/api/devices/{device_id}"): {"name": "Kitchen"},
    ("POST", "/api/devices/{device_id}/sign-out"): None,
    ("GET", "/api/playback/session"): None,
    ("POST", "/api/playback/heartbeat"): {
        "device_id": "missing",
        "song_index": 0,
        "offset_ms": 0,
    },
    ("POST", "/api/playback/take-over"): {"device_id": "missing"},
    ("POST", "/api/playback/reconnect"): {"device_id": "missing"},
    ("POST", "/api/playback/commands"): {
        "device_id": "missing",
        "command": "pause",
        "based_on_seq": 0,
        "fence": 0,
        "idempotency_key": "tenant-matrix",
    },
    ("POST", "/api/playback/commands/{command_id}/ack"): {
        "device_id": "missing",
        "result": "applied",
    },
    # ADR-0475 G3: the sender reads whether the speaker carried out its press
    ("GET", "/api/playback/commands/{command_id}"): None,
    # One device asks another of the same person's devices to start (ADR-0475 R2), held to the
    # same principal as a press (playback/start_asks.py)
    ("POST", "/api/playback/start-asks"): {
        "device_id": "missing",
        "target_device_id": "missing",
    },
    # The default speaker names one of the caller's own devices (ADR-0475), checked against the
    # caller's workspace and user (playback/default_speaker.py)
    ("PUT", "/api/devices/default-speaker"): {"device_id": "missing"},
    ("POST", "/api/playback/start-asks/{ask_id}/answer"): {
        "device_id": "missing",
        "asker_device_id": "missing",
        "result": "declined",
    },
    # Zone playback (venue zones; the same workspace principal as personal playback, so a
    # caller naming another workspace is refused before the zone is looked up).
    ("GET", "/api/zones/playback"): None,
    ("GET", "/api/zones/holding"): None,
    ("GET", "/api/zones/{zone_id}/playback/session"): None,
    ("POST", "/api/zones/{zone_id}/playback/heartbeat"): {
        "device_id": "missing",
        "song_index": 0,
        "offset_ms": 0,
    },
    ("POST", "/api/zones/{zone_id}/playback/take-over"): {"device_id": "missing"},
    ("POST", "/api/zones/{zone_id}/playback/reconnect"): {"device_id": "missing"},
    ("POST", "/api/zones/{zone_id}/playback/commands"): {
        "device_id": "missing",
        "command": "pause",
        "based_on_seq": 0,
        "fence": 0,
        "idempotency_key": "tenant-matrix-zone",
    },
    ("POST", "/api/zones/{zone_id}/playback/commands/{command_id}/ack"): {
        "device_id": "missing",
        "result": "applied",
    },
    ("POST", "/api/zones/{zone_id}/playback/hand-back"): {
        "device_id": "missing",
        "song_index": 0,
        "offset_ms": 0,
    },
    ("POST", "/api/rooms"): {"name": "Party", "settings": {}},
    ("GET", "/api/rooms/current"): None,
    ("GET", "/api/rooms/{room_id}"): None,
    ("PATCH", "/api/rooms/{room_id}/settings"): {"votes": False},
    ("POST", "/api/rooms/{room_id}/lock"): None,
    ("POST", "/api/rooms/{room_id}/unlock"): None,
    ("POST", "/api/rooms/{room_id}/code"): {"remove_everyone": False},
    ("POST", "/api/rooms/{room_id}/end"): None,
    ("POST", "/api/rooms/{room_id}/requests/{request_id}/approve"): None,
    ("POST", "/api/rooms/{room_id}/requests/{request_id}/pass"): None,
    # the host's browser reads and resolves accepted room requests (rooms/browser_requests.py)
    # what each of the workspace's devices can open, by song id (ADR-0475, local_media/api.py)
    ("GET", "/api/local-media/holdings"): None,
    ("GET", "/api/room-requests"): None,
    ("POST", "/api/room-requests/{request_id}/played"): None,
    ("POST", "/api/room-requests/{request_id}/dismiss"): None,
    ("POST", "/api/room-requests/{request_id}/waiting"): None,
    ("POST", "/api/rooms/{room_id}/guests/{guest_id}/approve"): None,
    ("POST", "/api/rooms/{room_id}/guests/{guest_id}/remove"): None,
    ("POST", "/api/rooms/{room_id}/guests/{guest_id}/ban"): None,
    ("POST", "/api/rooms/{room_id}/displays"): {"pairing_code": "ABC-123"},
    ("DELETE", "/api/rooms/{room_id}/displays"): None,
    ("DELETE", "/api/rooms/{room_id}/displays/{display_id}"): None,
    # ADR-0488: what a room does together, as the host's account reaches it
    ("GET", "/api/rooms/{room_id}/pulse"): None,
    ("GET", "/api/rooms/{room_id}/recap"): None,
    ("POST", "/api/rooms/{room_id}/rounds"): {},
    ("POST", "/api/rooms/{room_id}/rounds/{round_id}/close"): None,
    ("POST", "/api/rooms/{room_id}/rounds/{round_id}/cancel"): None,
    ("DELETE", "/api/rooms/{room_id}/requests/{request_id}/dedication"): None,
    ("GET", "/api/crowd-marks"): None,
    ("GET", "/api/room-recaps"): None,
    # song facts and planning over the caller's own catalogue (cloud.brain)
    **BRAIN_SCOPED,
    # favourites, listening, What Lucy remembers and room presets: the caller's own only
    **TASTE_SCOPED,
}


class People:
    """Three signed-in tokens: Alice, Bob, and a Bob token about to expire (for event streams)."""

    def __init__(self) -> None:
        def person(name: str, expires_at: float) -> Claims:
            return Claims(
                subject=f"user_{name}",
                issued_at=1_000,
                expires_at=expires_at,
                email=f"{name}@example.test",
                email_verified=True,
            )

        self.claims = {
            ALICE: person("alice", 4_000_000_000),
            BOB: person("bob", 4_000_000_000),
            BOB_BRIEF: person("bob", time.time() + 1.5),
        }

    def verify(self, token: str) -> Claims:
        try:
            return self.claims[token]
        except KeyError:
            raise BadSignature("unknown test token") from None


class Objects:
    """An in-memory object store that remembers every key it was asked about."""

    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}
        self.meta: dict[str, dict[str, str]] = {}
        self.touched: list[str] = []

    def put(self, key: str, content: bytes) -> None:
        self.data[key] = content
        self.meta[key] = {"sha256": hashlib.sha256(content).hexdigest()}

    def create_multipart_upload(self, _bucket, key, **_kwargs):
        self.touched.append(key)
        return "multipart-test"

    def presign_upload_part(self, _bucket, key, _upload_id, part_number, _ttl, **_kwargs):
        self.touched.append(key)
        return f"https://objects.test/{key}/{part_number}"

    def list_parts(self, _bucket, key, _upload_id):
        self.touched.append(key)
        return []

    def abort_multipart_upload(self, _bucket, key, _upload_id):
        self.touched.append(key)

    def head_object(self, _bucket, key):
        self.touched.append(key)
        return ObjectHead(key, len(self.data[key]), "etag", metadata=self.meta[key])

    def presign_get(self, _bucket, key, _ttl, _filename=None):
        self.touched.append(key)
        return f"https://objects.test/{key}?signed"

    def delete_object(self, _bucket, key):
        self.touched.append(key)
        self.data.pop(key, None)


@pytest.fixture(name="world")
def fixture_world(tmp_path, monkeypatch):
    """Alice and Bob signed up; Alice owns an upload, an asset, a derived file and events."""
    objects = Objects()
    for name in ("ACCOUNT_ID", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY"):
        monkeypatch.setenv(f"SELECTA_R2_{name}", "test")
    monkeypatch.setattr(storage_api, "R2Client", lambda *_args, **_kwargs: objects)
    monkeypatch.setenv("SELECTA_CHECKOUT_CONSENT_VERSION", CONSENT)
    monkeypatch.delenv("SELECTA_STRIPE_SECRET_KEY", raising=False)
    # Zone playback routes ship dark behind `business.zones`; on here, so the matrix proves
    # their workspace checks rather than the flag guard (the conftest resets flags after).
    from selecta import flags

    # The catalogue routes (ADR-0478) ship dark behind `library.art_lookup`, the upload dry run
    # behind `storage.upload_identity`, removing from the cloud library behind
    # `library.places`, one cloud hand-off behind `cloud.studio_seams` and the export by
    # catalogue song behind `cloud.one_mixer`, song edits behind `planner.song_edits`; on here
    # for the same reason.
    flags.use("+business.orgs +business.zones +library.art_embedded +library.art_lookup"
              " +storage.upload_identity +library.places +cloud.studio_seams +cloud.one_mixer"
              " +learning.lucy_memory +planner.song_edits")

    engine = make_engine(f"sqlite:///{tmp_path / 'cloud.sqlite'}")
    migrate.upgrade(engine)
    # Hosted media is a staff grant (ADR-0455); granted here so the upload and asset routes
    # reach their workspace checks rather than the flag guard.
    grant_hosted_media(engine)
    app = create_cloud_app(cloud_settings(), engine=engine, verifier=People())
    with TestClient(app) as client:
        workspace = {}
        for token in (ALICE, BOB):
            answer = client.post(
                "/api/onboarding/complete", headers=_auth(token), json={"age_confirmed": True}
            )
            assert answer.status_code == 201, answer.text
            workspace[token] = answer.json()["workspace_id"]
        alice_ws, bob_ws = workspace[ALICE], workspace[BOB]
        # cloud.move_to_cloud: each agrees to the upload statement before a first upload
        for token in (ALICE, BOB):
            agreed = client.post("/api/uploads/rights", headers=_auth(token), json={
                "version": personal_rights.STATEMENT_VERSION,
                "wording_sha256": personal_rights.WORDING_SHA256})
            assert agreed.status_code == 200, agreed.text

        planned = client.post(
            "/api/uploads/plan", headers=_auth(ALICE), json=SCOPED[("POST", "/api/uploads/plan")]
        )
        assert planned.status_code == 201, planned.text
        session_id = planned.json()["uploads"][0]["session"]["id"]

        asset_id = new_id()
        song = b"alice's song"
        objects.put(original_key(alice_ws, asset_id), song)
        derived = derived_key(alice_ws, "playback", "a" * 64, new_id(), "proxy.flac")
        objects.put(derived, b"derived audio")
        with transaction(engine, alice_ws) as conn:
            now = db_now(conn)
            conn.execute(
                assets.insert().values(
                    id=asset_id,
                    workspace_id=alice_ws,
                    original_key=original_key(alice_ws, asset_id),
                    size=len(song),
                    sha256=hashlib.sha256(song).hexdigest(),
                    format="flac",
                    duration_s=180.0,
                    sample_rate=44_100,
                    channels=2,
                    created_at=now,
                )
            )
            for owner, topic in ((alice_ws, "alice.secret"), (bob_ws, "bob.own")):
                conn.execute(
                    outbox_events.insert().values(
                        topic=topic, workspace_id=owner, payload={"x": 1}, created_at=now
                    )
                )

        yield {
            "client": client,
            "engine": engine,
            "objects": objects,
            "alice_ws": alice_ws,
            "bob_ws": bob_ws,
            "ids": {
                "session_id": session_id,
                "asset_id": asset_id,
                "flag_id": "lucy",
                "device_id": new_id(),
                "room_id": new_id(),
                "mix_id": new_id(),
                "job_id": new_id(),
                "display_id": new_id(),
                "request_id": new_id(),
                "guest_id": new_id(),
                "round_id": new_id(),
                "command_id": new_id(),
                "ask_id": new_id(),
                "zone_id": new_id(),
                "song_id": 1,
                "conversation": new_id(),
                "revision": new_id(),
                "proposal": new_id(),
                "key": new_id(),
                "message": new_id(),
                "draft": 1,
                "position": 1,
                "side": "a",
                "lane": "drums",
                "discovery_id": 1,
                "memory_id": new_id(),
                "preset_id": new_id(),
                "plan": new_id(),
                "action": new_id(),
            },
            "derived": derived,
            "alice_keys": {original_key(alice_ws, asset_id), derived, f"s/{session_id}/object"},
        }
    engine.dispose()


def _auth(token: str, workspace_id: str | None = None) -> dict[str, str]:
    # Origin as the app sends it, so origin checks pass and the workspace check decides.
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": new_id(),
        "Origin": "https://app.test",
    }
    if workspace_id:
        headers["X-Workspace-ID"] = workspace_id
    return headers


def _rows_of(engine, workspace_id) -> dict[str, list]:
    """Every row in every tenant table that belongs to this workspace, except the audit log
    (which may rightly record a refused attempt)."""
    found = {}
    with engine.connect() as conn:
        for table in metadata.sorted_tables:
            if "workspace_id" not in table.c or table.name.startswith("audit"):
                continue
            rows = conn.execute(sa.select(table).where(table.c.workspace_id == workspace_id)).all()
            found[table.name] = sorted(map(repr, rows))
    return found
