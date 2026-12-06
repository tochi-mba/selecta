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


def test_the_members_switches_lease_and_report_each_song_through_their_routes(cloud_engine):
    engine = cloud_engine
    app, ws = _member_app(engine)
    with transaction(engine, ws) as conn:
        in_cloud = _song(conn, ws, "1" * 64, "In Cloud")
        device_only = _song(conn, ws, "2" * 64, "Device Only")
        conn.execute(sa.insert(assets).values(
            id="asset-1", workspace_id=ws, sha256="1" * 64, size=1000, format="flac",
            original_key=original_key(ws, "asset-1"), created_at=db_now(conn),
        ))
    client = TestClient(app)

    def rows(revision: int) -> tuple[list[tuple], list[str]]:
        with transaction(engine, ws) as conn:
            items = conn.execute(sa.select(
                workspace_storage_migration_items.c.song_id,
                workspace_storage_migration_items.c.state,
                workspace_storage_migration_items.c.owner_device_id,
            ).where(workspace_storage_migration_items.c.mode_revision == revision)).all()
            moves = conn.execute(sa.select(workspace_storage_migrations.c.status).where(
                workspace_storage_migrations.c.mode_revision == revision)).scalars().all()
        return sorted(tuple(item) for item in items), list(moves)

    # PUT /api/account/music-storage to Cloud, with the upload statement confirmed in the same
    # request: kept, and no transfer starts (T-20261129-39ab)
    to_cloud = client.put("/api/account/music-storage", headers=HEADERS, json={
        "mode": "cloud", "rights_wording_sha256": personal_rights.WORDING_SHA256})
    assert to_cloud.status_code == 200, to_cloud.text
    assert to_cloud.json()["migration"] is None
    assert rows(to_cloud.json()["revision"]) == ([], [])
    with transaction(engine, ws) as conn:
        assert personal_rights.accepted(conn, ws)

    # PUT to Device: the migration, and a row a song (the cloud original is to be saved)
    to_device = client.put("/api/account/music-storage", headers=HEADERS, json={
        "mode": "device", "expected_revision": to_cloud.json()["revision"]})
    assert to_device.status_code == 200, to_device.text
    rev = to_device.json()["revision"]
    started = to_device.json()["migration"]
    assert (started["target_mode"], started["total"], started["verified"]) == ("device", 2, 1)

    # POST .../migration/lease: this device takes the song to save
    leased = client.post("/api/account/music-storage/migration/lease", headers=HEADERS,
                         json={"mode_revision": rev, "device_id": "phone"})
    assert leased.status_code == 200, leased.text
    assert [item["song_id"] for item in leased.json()["items"]] == [in_cloud]

    # POST .../migration/item: the copy is saved and checked, and the move is complete
    reported = client.post("/api/account/music-storage/migration/item", headers=HEADERS, json={
        "mode_revision": rev, "song_id": in_cloud, "state": "verified", "device_id": "phone",
        "asset_id": "asset-1"})
    assert reported.status_code == 200, reported.text
    assert (reported.json()["migration"]["status"], reported.json()["migration"]["verified"]) == (
        "completed", 2)
    assert rows(rev) == (
        sorted([(in_cloud, "verified", "phone"), (device_only, "verified", None)]), ["completed"])
    progress = client.get("/api/account/music-storage/migration", headers=HEADERS)
    assert progress.json()["migration"]["status"] == "completed"

    # a device still on the old revision is refused on both routes
    for path, payload in (
        ("/api/account/music-storage/migration/lease", {"mode_revision": rev - 1,
                                                         "device_id": "laptop"}),
        ("/api/account/music-storage/migration/item", {"mode_revision": rev - 1,
                                                        "song_id": in_cloud, "state": "failed"}),
    ):
        stale = client.post(path, headers=HEADERS, json=payload)
        assert stale.status_code == 409, f"{path} -> {stale.status_code}: {stale.text}"
        assert stale.json()["detail"]["code"] == "mode_revision_stale"


def test_a_switch_to_cloud_starts_no_transfer_and_ends_one_still_going(cloud_engine):
    engine = cloud_engine
    app, ws = _member_app(engine)
    with transaction(engine, ws) as conn:
        _song(conn, ws, "3" * 64, "Saved Later")
        conn.execute(sa.insert(assets).values(
            id="asset-3", workspace_id=ws, sha256="3" * 64, size=1000, format="flac",
            original_key=original_key(ws, "asset-3"), created_at=db_now(conn),
        ))
        _song(conn, ws, "4" * 64, "Never Uploaded")
        switch = {"actor_user_id": None, "workspace_kind": "personal", "workspace_role": "owner",
                  "hosted_media_granted": True}
        restoring = music_storage.switch_mode(conn, ws, target_mode=music_storage.DEVICE, **switch)
        assert restoring["migration"]["status"] == "active"
        # songs on this device are not counted towards Cloud, and nothing waits on them
        back = music_storage.switch_mode(conn, ws, target_mode=music_storage.CLOUD, **switch)
        assert back["migration"] is None
        moves = conn.execute(sa.select(
            workspace_storage_migrations.c.target_mode, workspace_storage_migrations.c.status,
        ).order_by(workspace_storage_migrations.c.mode_revision)).all()
        assert [tuple(move) for move in moves] == [("device", "superseded")]
        assert music_storage.lease_items(
            conn, ws, mode_revision=back["revision"], device_id="phone") == []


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
                title="In Cloud",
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
                title="Device Only",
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
        # Business workspace switches to its devices cleanly without personal_rights blockage:
        # s1's cloud original is to be saved on a device, s2 never left one.
        res = music_storage.switch_mode(
            conn,
            ws,
            target_mode=music_storage.DEVICE,
            actor_user_id="u-mig",
            workspace_kind="business",
            workspace_role="business_member",
            hosted_media_granted=True,
        )
        rev = res["revision"]
        assert res["migration"]["total"] == 2
        assert res["migration"]["verified"] == 1
        assert res["migration"]["pending"] == 1

        # Device A leases s1, then disconnects (simulate expired lease).
        leased_a = music_storage.lease_items(
            conn, ws, mode_revision=rev, device_id="dev-a", lease_ttl_s=-1.0
        )
        assert [item["song_id"] for item in leased_a] == [s1]

        # Device B reclaims the expired lease and verifies s1.
        leased_b = music_storage.lease_items(conn, ws, mode_revision=rev, device_id="dev-b")
        assert [item["song_id"] for item in leased_b] == [s1]
        done = music_storage.report_item(
            conn, ws, mode_revision=rev, song_id=s1, state="verified",
            device_id="dev-b", asset_id="asset-1",
        )
        assert done["status"] == "completed"
        assert done["verified"] == 2
        assert s1 != s2
