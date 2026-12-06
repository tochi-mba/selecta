"""Phase 3 tests: explicit workspace storage mode, full write/job fencing, multi-device leasing.

The member's storage-mode routes run on both databases (`cloud_engine`): on PostgreSQL the
storage-mode tables' row-level security refuses any row written outside the workspace's own
transaction, which SQLite never checks (T-20261129-911d).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from urllib.parse import urlparse

import sqlalchemy as sa
from cloud_helpers import GOOD_TOKEN, FakeVerifier, cloud_settings, grant_hosted_media
from cloud_world import HEADERS as WORLD_HEADERS
from cloud_world import add_asset, signed_up
from fastapi.testclient import TestClient

from selecta import flags
from selecta.api_cloud import create_cloud_app
from selecta.identity import accounts, music_storage
from selecta.identity.storage_mode_schema import (
    workspace_storage_migration_items,
    workspace_storage_migrations,
)
from selecta.local_media.hashes_schema import local_song_hashes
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


# -- saving the cloud library to a device (T-20261129-744e) --------------------------------------

_SWITCH = {"actor_user_id": None, "workspace_kind": "personal", "workspace_role": "owner",
           "hosted_media_granted": True}


def _items(conn, revision: int) -> dict[int, tuple[str, str | None]]:
    rows = conn.execute(sa.select(
        workspace_storage_migration_items.c.song_id, workspace_storage_migration_items.c.state,
        workspace_storage_migration_items.c.asset_id,
    ).where(workspace_storage_migration_items.c.mode_revision == revision)).all()
    return {int(row.song_id): (row.state, row.asset_id) for row in rows}


def test_the_switch_finds_a_cloud_copy_under_another_known_hash_and_never_a_venues(cloud_engine):
    """The list of songs to save finds each song's cloud copy as the rest of the account does
    (`store.cloud_copies`): an upload of one of its other known files counts, a venue's never."""
    engine = cloud_engine
    _app, ws = _member_app(engine)
    with transaction(engine, ws) as conn:
        now = db_now(conn)
        retagged = _song(conn, ws, "5" * 64, "Retagged")
        conn.execute(sa.insert(local_song_hashes).values(
            workspace_id=ws, content_sha256="6" * 64, song_id=retagged, created_at=now))
        at_a_venue = _song(conn, ws, "7" * 64, "Venue Copy")
        for asset_id, sha, venue in (("asset-6", "6" * 64, None), ("asset-7", "7" * 64, "venue-1")):
            conn.execute(sa.insert(assets).values(
                id=asset_id, workspace_id=ws, sha256=sha, size=1000, format="flac",
                original_key=original_key(ws, asset_id), created_at=now, venue_id=venue))
        switched = music_storage.switch_mode(conn, ws, target_mode=music_storage.DEVICE, **_SWITCH)
        assert _items(conn, switched["revision"]) == {
            retagged: ("pending", "asset-6"), at_a_venue: ("verified", None)}


def test_a_device_takes_back_at_once_the_songs_it_held_and_another_waits(cloud_engine):
    """A run stopped part way carries on at once on the same device; another device waits for
    the lease to run out (or for the songs to be put back)."""
    engine = cloud_engine
    _app, ws = _member_app(engine)
    with transaction(engine, ws) as conn:
        song = _song(conn, ws, "8" * 64, "Held")
        conn.execute(sa.insert(assets).values(
            id="asset-8", workspace_id=ws, sha256="8" * 64, size=1000, format="flac",
            original_key=original_key(ws, "asset-8"), created_at=db_now(conn)))
        rev = music_storage.switch_mode(
            conn, ws, target_mode=music_storage.DEVICE, **_SWITCH)["revision"]
        assert [item["song_id"] for item in music_storage.lease_items(
            conn, ws, mode_revision=rev, device_id="phone")] == [song]
        assert music_storage.lease_items(conn, ws, mode_revision=rev, device_id="laptop") == []
        assert [item["song_id"] for item in music_storage.lease_items(
            conn, ws, mode_revision=rev, device_id="phone")] == [song]
        # put back, any device takes it
        music_storage.report_item(conn, ws, mode_revision=rev, song_id=song, state="pending",
                                  device_id="phone")
        assert [item["song_id"] for item in music_storage.lease_items(
            conn, ws, mode_revision=rev, device_id="laptop")] == [song]


def _browser_page_sizes() -> tuple[int, int]:
    """The page sizes the browser asks for (web/src/cloud/MusicStorageSettings.tsx)."""
    source = (Path(__file__).resolve().parents[1] / "web" / "src" / "cloud"
              / "MusicStorageSettings.tsx").read_text(encoding="utf-8")
    sizes = dict(re.findall(r"export const (ASSET_PAGE|SONG_PAGE) = (\d+);", source))
    return int(sizes["ASSET_PAGE"]), int(sizes["SONG_PAGE"])


def test_saving_the_cloud_library_runs_through_the_routes_the_browser_calls(tmp_path, monkeypatch):
    """The browser's whole run (MusicStorageSection and RestoreCloudLibrary) against the real
    app: until 2026-12-06 it had only met mocks, and asked for a page of uploads the server
    refuses. Switch to On this device, read the uploads and the catalogue at the browser's page
    sizes, take the songs to save a few at a time, download each from its signed address and
    check it, report it, and the count in Account goes to zero with the switch complete."""
    asset_page, song_page = _browser_page_sizes()
    with signed_up(tmp_path, monkeypatch) as world:
        grant_hosted_media(world.engine, world.client.app)
        client, ws = world.client, world.workspace_id
        files = [f"song {n}".encode() * 40 for n in range(asset_page + 2)]
        for n, data in enumerate(files):
            add_asset(world.engine, world.objects, ws, data, name=f"Song {n}.wav")
        with transaction(world.engine, ws) as conn:
            for n, data in enumerate(files):
                _song(conn, ws, hashlib.sha256(data).hexdigest(), f"Song {n}")

        before = client.get("/api/account/music-storage", headers=WORLD_HEADERS).json()
        switched = client.put("/api/account/music-storage", headers=WORLD_HEADERS, json={
            "mode": "device", "expected_revision": before["revision"]})
        assert switched.status_code == 200, switched.text
        rev = switched.json()["revision"]
        assert switched.json()["migration"]["pending"] == len(files)

        # the catalogue and every upload, a page at a time, at the sizes the browser asks for
        songs = client.get(f"/api/local-media/songs?limit={song_page}", headers=WORLD_HEADERS)
        assert songs.status_code == 200, songs.text
        song_of = {song["content_sha256"]: song["id"] for song in songs.json()["songs"]}
        uploads: dict[str, dict] = {}
        query = f"/api/assets?limit={asset_page}"
        while query:
            page = client.get(query, headers=WORLD_HEADERS)
            assert page.status_code == 200, page.text
            uploads.update({asset["id"]: asset for asset in page.json()["assets"]})
            cursor = page.json()["next_cursor"]
            query = f"/api/assets?limit={asset_page}&cursor={cursor}" if cursor else ""
        assert len(uploads) == len(files)

        saved = 0
        while True:
            held = client.post("/api/account/music-storage/migration/lease",
                               headers=WORLD_HEADERS,
                               json={"mode_revision": rev, "device_id": "browser-1", "limit": 4})
            assert held.status_code == 200, held.text
            if not held.json()["items"]:
                break
            for item in held.json()["items"]:
                asset = uploads[item["asset_id"]]
                assert song_of[asset["sha256"]] == item["song_id"]
                signed = client.get(f"/api/assets/{asset['id']}/playback-url",
                                    headers=WORLD_HEADERS)
                assert signed.status_code == 200, signed.text
                bucket, key = urlparse(signed.json()["url"]).path.lstrip("/").split("/", 1)
                data = world.objects.objects[(bucket, key)].data
                assert (len(data), hashlib.sha256(data).hexdigest()) == (
                    asset["size"], asset["sha256"])
                told = client.post("/api/account/music-storage/migration/item",
                                   headers=WORLD_HEADERS,
                                   json={"mode_revision": rev, "song_id": item["song_id"],
                                         "state": "verified", "device_id": "browser-1",
                                         "asset_id": asset["id"]})
                assert told.status_code == 200, told.text
                saved += 1

        assert saved == len(files)
        after = client.get("/api/account/music-storage", headers=WORLD_HEADERS).json()
        migration = after["migration"]
        assert (migration["status"], migration["total"] - migration["verified"]) == (
            "completed", 0)
