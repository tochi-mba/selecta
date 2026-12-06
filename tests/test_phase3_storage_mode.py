"""Phase 3 tests: explicit workspace storage mode, full write/job fencing, multi-device leasing.

The member's storage-mode routes run on both databases (`cloud_engine`): on PostgreSQL the
storage-mode tables' row-level security refuses any row written outside the workspace's own
transaction, which SQLite never checks (T-20261129-911d).
"""

from __future__ import annotations

import sqlalchemy as sa
from cloud_helpers import GOOD_TOKEN, FakeVerifier, cloud_settings, grant_hosted_media
from fastapi.testclient import TestClient

from selecta import flags
from selecta.api_cloud import create_cloud_app
from selecta.identity import accounts, music_storage
from selecta.identity.storage_mode_schema import (
    workspace_storage_migration_items,
    workspace_storage_migrations,
)
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, make_engine, migrate, transaction
from selecta.storage import personal_rights
from selecta.storage.keys import original_key
from selecta.storage.schema import assets, upload_sessions
from selecta.work.enqueue import JobSpec
from selecta.work.schema import outbox_events
from selecta.work.store import JobStore

HEADERS = {"Authorization": f"Bearer {GOOD_TOKEN}"}


def _member_app(engine):
    """The cloud app over `engine`, its member signed up with hosted media granted."""
    verifier = FakeVerifier()
    app = create_cloud_app(cloud_settings(), engine=engine, verifier=verifier)
    with transaction(engine) as conn:
        principal = accounts.provision(conn, verifier.claims, age_confirmed=True)
    grant_hosted_media(engine, app)
    return app, principal.workspace.id


def _song(conn, workspace_id: str, sha: str, title: str) -> int:
    now = db_now(conn)
    return int(conn.execute(sa.insert(local_songs).values(
        workspace_id=workspace_id, content_sha256=sha, title=title, artist="A",
        duration_s=180.0, created_at=now, updated_at=now,
    )).inserted_primary_key[0])


def test_storage_mode_migration_has_no_pending_schema_drift(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'mode_schema.sqlite'}")
    migrate.upgrade(engine)
    try:
        assert migrate.pending_changes(engine) == []
    finally:
        engine.dispose()


def test_device_mode_fences_all_hosted_writes_uploads_and_worker_jobs(cloud_engine, monkeypatch):
    monkeypatch.setenv("SELECTA_FLAGS", "+cloud.studio_seams")
    engine = cloud_engine
    app, ws = _member_app(engine)
    with transaction(engine, ws) as conn:
        now = db_now(conn)
        # Seed an in-flight upload session and a queued hosted worker job.
        conn.execute(
            sa.insert(upload_sessions).values(
                id="up-1",
                workspace_id=ws,
                display_name="Track.flac",
                declared_size=2048,
                content_type="audio/flac",
                sha256="a" * 64,
                part_size=5 * 1024 * 1024,
                staging_key=f"w/{ws}/s/up-1",
                status="uploading",
                created_at=now,
                updated_at=now,
                expires_at=now + 3600.0,
            )
        )
    JobStore(engine).enqueue(
        JobSpec(
            workspace_id=ws,
            type="analyse.song",
            idempotency_key="ik-1",
            input_ref={"objects": []},
            est_cost_s=10.0,
        )
    )
    client = TestClient(app)

    # Switch explicitly to `device` mode.
    switched = client.put(
        "/api/account/music-storage", json={"mode": "device"}, headers=HEADERS
    )
    assert switched.status_code == 200, switched.text
    body = switched.json()
    assert body["mode"] == "device"
    assert body["revision"] == 2
    assert body["fenced"]["aborted_uploads"] == 1
    assert body["fenced"]["fenced_jobs"] == 1
    # The change is told to the workspace's own pages: the event names the topic and the
    # workspace the right way round (PostgreSQL refuses the row otherwise, SQLite does not).
    with engine.connect() as conn:
        [told] = conn.execute(sa.select(outbox_events).where(
            outbox_events.c.topic == music_storage.TOPIC)).mappings().all()
    assert told["workspace_id"] == ws
    assert told["payload"]["mode"] == "device" and told["payload"]["revision"] == 2

    # /api/account must agree cleanly (no experience.hosted contradiction!).
    acct = client.get("/api/account", headers=HEADERS).json()
    assert acct["experience"]["hosted"] is False
    assert acct["experience"]["music_storage"]["mode"] == "device"

    # Every hosted write family, cloud.studio_seams and storage.upload_identity included, must
    # be refused with 409 device_storage_mode.
    with flags.bound({
        "cloud.uploads": True,
        "storage.upload_identity": True,
        "cloud.hosted_render": True,
        "cloud.studio_seams": True,
    }):
        for path, payload in (
            ("/api/uploads/plan", {"files": []}),
            ("/api/uploads/preview", {"files": []}),
            ("/api/hosted/seams", {"a": 1, "b": 2}),
            ("/api/hosted/songs/prepare", {}),
        ):
            ans = client.post(path, json=payload, headers=HEADERS)
            assert ans.status_code == 409, f"{path} -> {ans.status_code}: {ans.text}"
            assert ans.json()["detail"]["code"] == "device_storage_mode"

    # Switching back to cloud increments revision; stale revision header is rejected!
    back = client.put(
        "/api/account/music-storage",
        json={"mode": "cloud", "expected_revision": 2},
        headers=HEADERS,
    )
    assert back.status_code == 200
    assert back.json()["revision"] == 3

    stale = client.post(
        "/api/uploads/preview",
        json={"files": []},
        headers={**HEADERS, "X-Storage-Mode-Revision": "2"},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "mode_revision_stale"


def test_the_members_move_to_cloud_leases_and_reports_each_song_through_its_routes(cloud_engine):
    engine = cloud_engine
    app, ws = _member_app(engine)
    with transaction(engine, ws) as conn:
        kept = _song(conn, ws, "1" * 64, "Already Cloud")
        needs = _song(conn, ws, "2" * 64, "Needs Upload")
        conn.execute(sa.insert(assets).values(
            id="asset-1", workspace_id=ws, sha256="1" * 64, size=1000, format="flac",
            original_key=original_key(ws, "asset-1"), created_at=db_now(conn),
        ))
    client = TestClient(app)

    # PUT /api/account/music-storage: the switch writes the migration and a row a song, and
    # keeps the upload statement confirmed with it
    moved = client.put("/api/account/music-storage", headers=HEADERS, json={
        "mode": "cloud", "rights_wording_sha256": personal_rights.WORDING_SHA256})
    assert moved.status_code == 200, moved.text
    rev = moved.json()["revision"]
    assert moved.json()["migration"]["target_mode"] == "cloud"
    assert (moved.json()["migration"]["total"], moved.json()["migration"]["verified"]) == (2, 1)
    with transaction(engine, ws) as conn:
        assert personal_rights.accepted(conn, ws)

    # POST .../migration/lease: this device takes the song still to upload
    leased = client.post("/api/account/music-storage/migration/lease", headers=HEADERS,
                         json={"mode_revision": rev, "device_id": "phone"})
    assert leased.status_code == 200, leased.text
    assert [item["song_id"] for item in leased.json()["items"]] == [needs]

    # POST .../migration/item: the song is verified, and the move is complete
    reported = client.post("/api/account/music-storage/migration/item", headers=HEADERS, json={
        "mode_revision": rev, "song_id": needs, "state": "verified", "device_id": "phone",
        "asset_id": "asset-2"})
    assert reported.status_code == 200, reported.text
    assert reported.json()["migration"]["status"] == "completed"
    assert reported.json()["migration"]["verified"] == 2

    with transaction(engine, ws) as conn:
        rows = conn.execute(sa.select(
            workspace_storage_migration_items.c.song_id,
            workspace_storage_migration_items.c.state,
            workspace_storage_migration_items.c.owner_device_id,
        ).where(workspace_storage_migration_items.c.mode_revision == rev)).all()
        [status] = conn.execute(sa.select(workspace_storage_migrations.c.status).where(
            workspace_storage_migrations.c.mode_revision == rev)).scalars().all()
    assert sorted(tuple(row) for row in rows) == sorted(
        [(kept, "verified", None), (needs, "verified", "phone")])
    assert status == "completed"
    progress = client.get("/api/account/music-storage/migration", headers=HEADERS)
    assert progress.json()["migration"]["status"] == "completed"

    # a device still on the old revision is refused on both routes, and writes nothing
    for path, payload in (
        ("/api/account/music-storage/migration/lease", {"mode_revision": rev - 1,
                                                         "device_id": "laptop"}),
        ("/api/account/music-storage/migration/item", {"mode_revision": rev - 1,
                                                        "song_id": needs, "state": "failed"}),
    ):
        stale = client.post(path, headers=HEADERS, json=payload)
        assert stale.status_code == 409, f"{path} -> {stale.status_code}: {stale.text}"
        assert stale.json()["detail"]["code"] == "mode_revision_stale"


def test_multidevice_migration_leasing_reattaches_verified_copies_and_hands_off(cloud_engine):
    engine = cloud_engine
    from selecta.identity.schema import users, workspaces

    ws = "ws-mig"
    with transaction(engine) as conn:
        now = db_now(conn)
        conn.execute(
            sa.insert(users).values(
                id="u-mig", auth_subject="sub-mig", email="m@example.test", created_at=now
            )
        )
        conn.execute(
            sa.insert(workspaces).values(
                id=ws, name="Studio", kind="business", owner_user_id="u-mig", created_at=now
            )
        )
        s1 = conn.execute(
            sa.insert(local_songs).values(
                workspace_id=ws,
                content_sha256="1" * 64,
                title="Already Cloud",
                artist="A",
                duration_s=180.0,
                created_at=now,
                updated_at=now,
            )
        ).inserted_primary_key[0]
        s2 = conn.execute(
            sa.insert(local_songs).values(
                workspace_id=ws,
                content_sha256="2" * 64,
                title="Needs Upload",
                artist="B",
                duration_s=180.0,
                created_at=now,
                updated_at=now,
            )
        ).inserted_primary_key[0]
        # s1 already has a verified cloud asset.
        conn.execute(
            sa.insert(assets).values(
                id="asset-1",
                workspace_id=ws,
                sha256="1" * 64,
                size=1000,
                format="flac",
                original_key=original_key(ws, "asset-1"),
                created_at=now,
            )
        )

    with transaction(engine, ws) as conn:
        # Business workspace switches cleanly without personal_rights blockage.
        res = music_storage.switch_mode(
            conn,
            ws,
            target_mode=music_storage.CLOUD,
            actor_user_id="u-mig",
            workspace_kind="business",
            workspace_role="business_member",
            hosted_media_granted=True,
        )
        rev = res["revision"]
        assert res["migration"]["total"] == 2
        assert res["migration"]["verified"] == 1
        assert res["migration"]["pending"] == 1

        # Device A leases s2, then disconnects (simulate expired lease).
        leased_a = music_storage.lease_items(
            conn, ws, mode_revision=rev, device_id="dev-a", lease_ttl_s=-1.0
        )
        assert [item["song_id"] for item in leased_a] == [s2]

        # Device B reclaims the expired lease and verifies s2.
        leased_b = music_storage.lease_items(conn, ws, mode_revision=rev, device_id="dev-b")
        assert [item["song_id"] for item in leased_b] == [s2]
        done = music_storage.report_item(
            conn, ws, mode_revision=rev, song_id=s2, state="verified",
            device_id="dev-b", asset_id="asset-2",
        )
        assert done["status"] == "completed"
        assert done["verified"] == 2
        assert s1 != s2
