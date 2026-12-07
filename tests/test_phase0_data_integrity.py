"""Regression tests for Phase 0C data-loss, race, and cache integrity fixes (D1-D5)."""

from __future__ import annotations

import sqlalchemy as sa
from support.cloud_storage_fakes import FakeS3

from selecta import cloud_mixes, flags, hosted_render
from selecta.engine_store.schema import analysis
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, make_engine, migrate, new_id, transaction
from selecta.storage import deletion, maintenance, shared_derivations
from selecta.storage.keys import Bucket, original_key
from selecta.storage.schema import assets, upload_sessions
from selecta.work.schema import artifacts


def _insert_song_row(conn, workspace_id: str, asset_id: str, sha: str, title: str, now: float):
    conn.execute(
        sa.insert(upload_sessions).values(
            id=asset_id,
            workspace_id=workspace_id,
            display_name=title,
            declared_size=1024,
            content_type="audio/flac",
            sha256=sha,
            part_size=5 * 1024 * 1024,
            staging_key=f"w/{workspace_id}/s/{asset_id}",
            status="accepted",
            created_at=now,
            updated_at=now,
            expires_at=now + 3600.0,
        )
    )
    conn.execute(
        sa.insert(assets).values(
            id=asset_id,
            workspace_id=workspace_id,
            sha256=sha,
            size=1024,
            duration_s=180.0,
            format="flac",
            sample_rate=44100,
            channels=2,
            original_key=original_key(workspace_id, asset_id),
            created_at=now,
        )
    )


def _seed_workspace_and_song(engine, workspace_id: str, asset_id: str, sha: str, title: str):
    from selecta.identity.schema import users, workspaces

    with transaction(engine) as conn:
        now = db_now(conn)
        uid = f"u-{workspace_id}"
        conn.execute(
            sa.insert(users).values(
                id=uid,
                auth_subject=f"sub-{workspace_id}",
                email=f"{workspace_id}@example.test",
                created_at=now,
            )
        )
        conn.execute(
            sa.insert(workspaces).values(
                id=workspace_id,
                name=workspace_id,
                kind="personal",
                owner_user_id=uid,
                created_at=now,
            )
        )
        _insert_song_row(conn, workspace_id, asset_id, sha, title, now)


def test_purging_song_preserves_protected_cloud_mix_revision(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'd1.sqlite'}")
    migrate.upgrade(engine)
    try:
        sha_a = "a" * 64
        sha_b = "b" * 64
        _seed_workspace_and_song(engine, "ws-1", "asset-a", sha_a, "Song A")
        with transaction(engine, "ws-1") as conn:
            _insert_song_row(conn, "ws-1", "asset-b", sha_b, "Song B", db_now(conn))
        made = cloud_mixes.create(engine, "ws-1", "u-ws-1", "Saved Mix", ["asset-a", "asset-b"])
        mix_id = made["mix_id"]

        # Soft-delete asset-a and run physical deletion drain.
        with transaction(engine, "ws-1") as conn:
            deletion.tombstone(conn, "ws-1", deletion.DeletionKind.SONG, "asset-a")
            conn.execute(
                sa.update(deletion.deletions).values(physical_after=0.0)
            )
        objects = FakeS3()
        objects.put_object(
            maintenance.DEFAULT_BUCKETS.name(Bucket.ORIGINALS),
            original_key("ws-1", "asset-a"),
            b"fake-audio",
        )
        report = maintenance.drain_physical_deletions(engine, objects)
        assert report.completed == 1

        # The saved Cloud Mix revision MUST survive, with song A marked unavailable.
        after = cloud_mixes.read(engine, "ws-1", mix_id)
        assert after["mix"]["mix_id"] == mix_id
        avail = {song["id"]: song["available"] for song in after["mix"]["songs"]}
        assert avail == {"asset-a": False, "asset-b": True}
    finally:
        engine.dispose()


def test_cloud_mix_facts_reads_engine_store_analysis(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'd2.sqlite'}")
    migrate.upgrade(engine)
    try:
        sha_a = "c" * 64
        sha_b = "d" * 64
        _seed_workspace_and_song(engine, "ws-2", "asset-1", sha_a, "Track One")
        with transaction(engine, "ws-2") as conn:
            now = db_now(conn)
            _insert_song_row(conn, "ws-2", "asset-2", sha_b, "Track Two", now)
            s1 = conn.execute(
                sa.insert(local_songs).values(
                    workspace_id="ws-2",
                    content_sha256=sha_a,
                    title="Track One",
                    artist="Artist",
                    duration_s=180.0,
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
            s2 = conn.execute(
                sa.insert(local_songs).values(
                    workspace_id="ws-2",
                    content_sha256=sha_b,
                    title="Track Two",
                    artist="Artist",
                    duration_s=180.0,
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
            conn.execute(
                sa.insert(analysis).values(
                    song_id=s1,
                    workspace_id="ws-2",
                    version=3,
                    bpm=124.0,
                    camelot="8A",
                    energy=0.72,
                )
            )
            conn.execute(
                sa.insert(analysis).values(
                    song_id=s2,
                    workspace_id="ws-2",
                    version=3,
                    bpm=125.0,
                    camelot="9A",
                    energy=0.78,
                )
            )
        made = cloud_mixes.create(engine, "ws-2", "u-ws-2", "Measured Mix", ["asset-1", "asset-2"])
        assert made["songs"][0]["facts"]["bpm"] == 124.0
        assert made["songs"][0]["facts"]["camelot"] == "8A"
        assert made["seams"][0]["basis"] != "unanalysed"
    finally:
        engine.dispose()


def test_shared_derivations_write_is_idempotent_under_duplicate_insert(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'd3.sqlite'}")
    migrate.upgrade(engine)
    try:
        sha = "e" * 64
        _seed_workspace_and_song(engine, "ws-3", "asset-e", sha, "Shared Track")
        with flags.bound({"cloud.hosted_dedupe": True}), transaction(engine) as conn:
            assert shared_derivations.write_shared(
                conn,
                workspace_id="ws-3",
                asset_id="asset-e",
                sha256=sha,
                kind="analysis",
                analysis_version="v3",
                payload={"bpm": 122.0},
                source="server",
            )
            # Second write for same key must succeed cleanly without IntegrityError.
            assert shared_derivations.write_shared(
                conn,
                workspace_id="ws-3",
                asset_id="asset-e",
                sha256=sha,
                kind="analysis",
                analysis_version="v3",
                payload={"bpm": 122.0},
                source="server",
            )
            got = shared_derivations.read_shared(
                conn,
                workspace_id="ws-3",
                sha256=sha,
                kind="analysis",
                analysis_version="v3",
            )
            assert got == {"bpm": 122.0}
    finally:
        engine.dispose()


def test_hosted_artifact_lookup_updates_stale_last_used_at(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'd4.sqlite'}")
    migrate.upgrade(engine)
    try:
        sha = "f" * 64
        _seed_workspace_and_song(engine, "ws-4", "asset-f", sha, "LRU Track")
        art_id = new_id()
        with transaction(engine, "ws-4") as conn:
            conn.execute(
                sa.insert(artifacts).values(
                    id=art_id,
                    workspace_id="ws-4",
                    kind="analysis",
                    input_hash="hash-lru",
                    keys=[],
                    checksum="hash-lru",
                    size_bytes=128,
                    provenance={},
                    protected=False,
                    created_at=100.0,
                    last_used_at=100.0,
                )
            )
        with transaction(engine, "ws-4") as conn:
            row = hosted_render._artifact(conn, "ws-4", "analysis", "hash-lru")
            assert row is not None
        with transaction(engine, "ws-4") as conn:
            updated = conn.execute(
                sa.select(artifacts.c.last_used_at).where(artifacts.c.id == art_id)
            ).scalar_one()
            assert float(updated) > 100.0
    finally:
        engine.dispose()
