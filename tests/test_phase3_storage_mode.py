"""Phase 3 tests: explicit workspace storage mode, full write/job fencing, multi-device leasing."""

from __future__ import annotations

import sqlalchemy as sa
from cloud_helpers import GOOD_TOKEN, grant_hosted_media, make_cloud_app
from fastapi.testclient import TestClient

from selecta import flags
from selecta.identity import accounts, music_storage
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, make_engine, migrate, transaction
from selecta.storage.keys import original_key
from selecta.storage.schema import assets, upload_sessions
from selecta.work.enqueue import JobSpec
from selecta.work.schema import outbox_events
from selecta.work.store import JobStore


def test_storage_mode_migration_has_no_pending_schema_drift(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'mode_schema.sqlite'}")
    migrate.upgrade(engine)
    try:
        assert migrate.pending_changes(engine) == []
    finally:
        engine.dispose()


def test_device_mode_fences_all_hosted_writes_uploads_and_worker_jobs(tmp_path, monkeypatch):
    monkeypatch.setenv("SELECTA_FLAGS", "+cloud.studio_seams")
    app, engine, verifier = make_cloud_app(tmp_path)
    try:
        with transaction(engine) as conn:
            principal = accounts.provision(conn, verifier.claims, age_confirmed=True)
            ws = principal.workspace.id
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
        grant_hosted_media(engine, app)
        client = TestClient(app)
        headers = {"Authorization": f"Bearer {GOOD_TOKEN}"}

        # Switch explicitly to `device` mode.
        switched = client.put(
            "/api/account/music-storage", json={"mode": "device"}, headers=headers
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
        acct = client.get("/api/account", headers=headers).json()
        assert acct["experience"]["hosted"] is False
        assert acct["experience"]["music_storage"]["mode"] == "device"

        # Every hosted write family — including cloud.studio_seams and storage.upload_identity —
        # must be refused with 409 device_storage_mode!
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
                ans = client.post(path, json=payload, headers=headers)
                assert ans.status_code == 409, f"{path} -> {ans.status_code}: {ans.text}"
                assert ans.json()["detail"]["code"] == "device_storage_mode"

        # Switching back to cloud increments revision; stale revision header is rejected!
        back = client.put(
            "/api/account/music-storage",
            json={"mode": "cloud", "expected_revision": 2},
            headers=headers,
        )
        assert back.status_code == 200
        assert back.json()["revision"] == 3

        stale = client.post(
            "/api/uploads/preview",
            json={"files": []},
            headers={**headers, "X-Storage-Mode-Revision": "2"},
        )
        assert stale.status_code == 409
        assert stale.json()["detail"]["code"] == "mode_revision_stale"
    finally:
        engine.dispose()


def test_multidevice_migration_leasing_reattaches_verified_copies_and_hands_off(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'lease.sqlite'}")
    migrate.upgrade(engine)
    try:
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
    finally:
        engine.dispose()
