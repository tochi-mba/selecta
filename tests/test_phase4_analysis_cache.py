"""Phase 4 tests: verified content-addressed analysis reuse, audio_id timing, possession proof."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import sqlalchemy as sa
from support.cloud_storage_fakes import FakeS3

from selecta import flags, hosted_analysis_cache
from selecta.engine_store import EngineStore, facts_store
from selecta.engine_store.facts import SongFacts
from selecta.engine_store.songs import audio_features_key
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, make_engine, migrate, transaction
from selecta.storage.artifacts import DEFAULT_BUCKETS, LocalArtifactStore
from selecta.storage.keys import Bucket, original_key, workspace_of
from selecta.storage.schema import assets, shared_derivations


def _seed_asset(engine, ws: str, asset_id: str, sha: str):
    from selecta.identity.schema import users, workspaces

    with transaction(engine) as conn:
        now = db_now(conn)
        conn.execute(
            sa.insert(users).values(
                id=f"u-{ws}", auth_subject=f"sub-{ws}", email=f"{ws}@example.test", created_at=now
            )
        )
        conn.execute(
            sa.insert(workspaces).values(
                id=ws, name=ws, kind="personal", owner_user_id=f"u-{ws}", created_at=now
            )
        )
        conn.execute(
            sa.insert(assets).values(
                id=asset_id,
                workspace_id=ws,
                sha256=sha,
                size=2048,
                duration_s=180.0,
                format="flac",
                original_key=original_key(ws, asset_id),
                created_at=now,
            )
        )


def _write_npz(path: Path, *, duration: float = 180.0):
    summary = {"bpm": 124.0, "camelot": "8A", "lufs": -9.0, "peak_db": -1.0, "duration": duration}
    np.savez_compressed(
        path,
        beats=np.array([0.5, 1.0], dtype=np.float32),
        summary=np.array(json.dumps(summary)),
    )


def test_cross_workspace_analysis_reuse_requires_possession_and_leaks_zero_tenant_keys(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'p4.sqlite'}")
    migrate.upgrade(engine)
    try:
        sha = "1" * 64
        _seed_asset(engine, "ws-a", "asset-a", sha)
        _seed_asset(engine, "ws-b", "asset-b", sha)
        _seed_asset(engine, "ws-c", "asset-c", "2" * 64)  # does NOT possess sha!

        objects = FakeS3()
        npz = tmp_path / "a.npz"
        _write_npz(npz, duration=180.0)
        spec = hosted_analysis_cache.spec_version(beats_checkpoint="small0", key_model="skey-v1")

        with flags.bound({"cloud.hosted_dedupe": True}):
            with transaction(engine) as conn:
                published = hosted_analysis_cache.publish_verified_analysis(
                    conn,
                    objects,
                    workspace_id="ws-a",
                    asset_id="asset-a",
                    source_sha256=sha,
                    spec=spec,
                    local_npz_path=npz,
                    summary={
                        "bpm": 124.0, "camelot": "8A", "lufs": -9.0,
                        "peak_db": -1.0, "duration": 180.0,
                    },
                    audio_id="a1:" + ("9" * 64),
                )
                assert published is not None
                # Shared R2 key is strictly tenant-free (workspace_of == None)!
                assert workspace_of(published["shared_key"]) is None
                assert "ws-a" not in published["shared_key"]

                # Workspace B holds the verified original -> exact hit!
                hit_b = hosted_analysis_cache.lookup_verified_analysis(
                    conn, workspace_id="ws-b", source_sha256=sha, spec=spec
                )
                assert hit_b is not None and hit_b["match"] == "exact_sha256"

                # Workspace C does NOT hold sha -> strict None (zero cross-tenant oracle)!
                miss_c = hosted_analysis_cache.lookup_verified_analysis(
                    conn, workspace_id="ws-c", source_sha256=sha, spec=spec
                )
                assert miss_c is None

                # Version change (e.g. model upgrade) misses old cache cleanly.
                new_spec = hosted_analysis_cache.spec_version(
                    beats_checkpoint="final0", key_model="skey-v1"
                )
                assert (
                    hosted_analysis_cache.lookup_verified_analysis(
                        conn, workspace_id="ws-b", source_sha256=sha, spec=new_spec
                    )
                    is None
                )

                # Verify shared_derivations payload has zero workspace IDs.
                row = conn.execute(sa.select(shared_derivations.c.payload)).scalar_one()
                assert "ws-a" not in json.dumps(row)

            # Worker-side materialization verifies checksum; corrupt blob returns None!
            out = tmp_path / "mat.npz"
            assert hosted_analysis_cache.materialize_in_worker(objects, hit_b, out) == out
            objects.put_object(
                DEFAULT_BUCKETS.name(Bucket.DERIVED), hit_b["shared_key"], b"corrupted"
            )
            bad = hosted_analysis_cache.materialize_in_worker(
                objects, hit_b, tmp_path / "bad.npz"
            )
            assert bad is None
    finally:
        engine.dispose()


def test_retagged_audio_id_verifies_timing_before_reuse(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'p4_retag.sqlite'}")
    migrate.upgrade(engine)
    try:
        sha_orig = "3" * 64
        sha_retag = "4" * 64
        audio_id = "a1:" + ("7" * 64)
        _seed_asset(engine, "ws-a", "a1", sha_orig)
        _seed_asset(engine, "ws-b", "b1", sha_retag)
        objects = FakeS3()
        npz = tmp_path / "orig.npz"
        _write_npz(npz, duration=200.0)
        spec = hosted_analysis_cache.spec_version()

        with flags.bound({"cloud.hosted_dedupe": True}), transaction(engine) as conn:
            hosted_analysis_cache.publish_verified_analysis(
                conn,
                objects,
                workspace_id="ws-a",
                asset_id="a1",
                source_sha256=sha_orig,
                spec=spec,
                local_npz_path=npz,
                summary={"bpm": 120.0, "duration": 200.0},
                audio_id=audio_id,
            )
            # Same audio_id & matching decoded duration -> reuses verified analysis!
            hit = hosted_analysis_cache.lookup_verified_analysis(
                conn,
                workspace_id="ws-b",
                source_sha256=sha_retag,
                spec=spec,
                audio_id=audio_id,
                decoded_duration_s=200.01,
            )
            assert hit is not None and hit["match"] == "verified_audio_id"

            # Trimmed edit (2.5s shorter) with same audio_id -> MUST refuse timing reuse!
            trimmed = hosted_analysis_cache.lookup_verified_analysis(
                conn,
                workspace_id="ws-b",
                source_sha256=sha_retag,
                spec=spec,
                audio_id=audio_id,
                decoded_duration_s=197.5,
            )
            assert trimmed is None
    finally:
        engine.dispose()


def test_facts_store_writes_audio_features_key_for_retagged_reuse(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'p4_facts.sqlite'}")
    migrate.upgrade(engine)
    try:
        sha = "5" * 64
        audio_id = "a1:" + ("6" * 64)
        _seed_asset(engine, "ws-f", "af", sha)
        with transaction(engine, "ws-f") as conn:
            now = db_now(conn)
            song_id = conn.execute(
                sa.insert(local_songs).values(
                    workspace_id="ws-f",
                    content_sha256=sha,
                    audio_id=audio_id,
                    title="Retagged",
                    artist="DJ",
                    duration_s=180.0,
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
        artifacts = LocalArtifactStore(tmp_path / "art")
        store = EngineStore(engine, "ws-f")
        bars = 16
        facts = SongFacts(
            implementation="python-beatthis-3",
            source="worker",
            bpm=124.0,
            constant_tempo=True,
            grid_confidence=0.95,
            beats_per_bar=4,
            key="A minor",
            camelot="8A",
            key_confidence=0.9,
            key_agrees_chroma=True,
            lufs=-9.0,
            peak_db=-1.0,
            energy=0.7,
            sections=[
                {
                    "start_bar": 0,
                    "end_bar": bars,
                    "label": "verse",
                    "energy": 0.7,
                    "group": 0,
                    "chorus_prob": 0.2,
                }
            ],
            arrays={
                "beats": np.arange(bars * 4, dtype=np.float32) * 0.5,
                "bar_starts": np.arange(0, bars * 4, 4, dtype=np.int64),
                "energy_bars": np.full(bars, 0.7, dtype=np.float32),
                "low_share_bars": np.full(bars, 0.3, dtype=np.float32),
                "rms_db_bars": np.full(bars, -10.0, dtype=np.float32),
                "chroma_bars": np.full((bars, 12), 1.0 / 12.0, dtype=np.float32),
                "mfcc_bars": np.zeros((bars, 13), dtype=np.float32),
            },
        )
        facts_store.save(
            store, artifacts, int(song_id), facts, content_sha256=sha, audio_id=audio_id
        )
        assert artifacts.exists(audio_features_key("ws-f", audio_id, 3))
    finally:
        engine.dispose()
