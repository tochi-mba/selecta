"""Phase 6 tests: exact post-selection transition clip caching and saved-mix listening notices."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import sqlalchemy as sa
from brain_helpers import sha_for, song_info

from selecta import hosted_brain
from selecta.config import SAMPLE_RATE
from selecta.engine_store import EngineStore, mix_render_reviews
from selecta.engine_store.mixes import StoreMixes
from selecta.engine_store.schema import drafts, queue
from selecta.identity.schema import users, workspaces
from selecta.local_media.schema import local_songs
from selecta.persistence import make_engine, migrate, new_id, transaction
from selecta.planner.choose import choose_transition
from selecta.render.cache_key import is_cacheable, seam_cache_key
from selecta.render.engine import Rendered
from selecta.render.script import Curve, Part, TransitionScript, Warp
from selecta.render.seam_cache import (
    drop_unreferenced_seams,
    evict_over_budget,
    make_cached_render_fn,
    publish_seam_render,
)
from selecta.storage.artifacts import Buckets
from selecta.storage.keys import original_key, shared_seam_key
from selecta.storage.objects import DeleteReport, R2Error
from selecta.storage.schema import assets
from selecta.storage.seam_cache_schema import shared_seam_renders


class _MemObjects:
    """In-memory ObjectClient for deterministic R2 cache testing."""

    def __init__(self) -> None:
        self.blobs: dict[tuple[str, str], bytes] = {}
        self.deleted: list[tuple[str, str]] = []

    def put_object(self, bucket: str, key: str, source: Path, **_kw) -> None:
        self.blobs[(bucket, key)] = source.read_bytes()

    def get_object(self, bucket: str, key: str, dest: Path) -> Path:
        if (bucket, key) not in self.blobs:
            raise R2Error(f"missing {bucket}/{key}")
        dest.write_bytes(self.blobs[(bucket, key)])
        return dest

    def delete_objects(self, bucket: str, keys: list[str]) -> DeleteReport:
        removed = []
        for key in keys:
            self.blobs.pop((bucket, key), None)
            self.deleted.append((bucket, key))
            removed.append(key)
        return DeleteReport(deleted=tuple(removed), failed=())


def _script(a, b, *, a_start: float = 120.0, b_end: float = 16.0, style: str = "bass_swap_blend"):
    return TransitionScript(
        style=style,
        duration=16.0,
        a=Part(song=a, warp=Warp.identity(0.0, a_start, 16.0), gain=Curve.constant(1.0)),
        b=Part(song=b, warp=Warp.identity(0.0, max(0.0, b_end - 16.0), 16.0)),
        overlap=(0.0, 16.0),
        expects_beats_aligned=True,
    )


def _setup_workspace(engine, ws: str, user: str) -> None:
    with transaction(engine) as conn:
        conn.execute(
            users.insert().values(
                id=user, auth_subject=f"auth|{user}", email_verified=True,
                timezone="UTC", age_confirmed=True, created_at=0.0,
            )
        )
        conn.execute(
            workspaces.insert().values(
                id=ws, name=f"WS {ws}", kind="personal", owner_user_id=user, created_at=0.0,
            )
        )


def _add_asset(engine, ws: str, asset_id: str, sha: str, deleted_at: float | None = None) -> None:
    with transaction(engine, ws) as conn:
        conn.execute(
            assets.insert().values(
                id=asset_id, workspace_id=ws, original_key=original_key(ws, asset_id),
                size=4096, sha256=sha, format="flac", duration_s=180.0,
                sample_rate=SAMPLE_RATE, channels=2, created_at=1.0, deleted_at=deleted_at,
            )
        )


def test_phase6_migrations_have_zero_schema_drift(tmp_path: Path):
    engine = make_engine(f"sqlite:///{tmp_path / 'p6.sqlite'}")
    migrate.upgrade(engine)
    assert migrate.pending_changes(engine) == []
    engine.dispose()


def test_seam_cache_key_is_non_commutative_and_spec_sensitive():
    a = song_info(1, 1, title="One", artist="A")
    b = song_info(2, 2, title="Two", artist="B")
    sha_a, sha_b = sha_for(1), sha_for(2)

    s_ab = _script(a, b, a_start=120.0, b_end=16.0)
    k_ab = seam_cache_key(sha_a, sha_b, s_ab)
    k_ba = seam_cache_key(sha_b, sha_a, s_ab)
    assert k_ab != k_ba, "(A, B) and (B, A) must never share a cache key"

    s_shifted = _script(a, b, a_start=124.0, b_end=16.0)
    assert seam_cache_key(sha_a, sha_b, s_shifted) != k_ab

    b_louder = replace(b, lufs=b.lufs - 3.0)
    s_louder = _script(a, b_louder, a_start=120.0, b_end=16.0)
    assert seam_cache_key(sha_a, sha_b, s_louder) != k_ab

    assert seam_cache_key(sha_a, sha_b, s_ab, render_version=999) != k_ab
    assert is_cacheable(s_ab, sha_a, sha_b)
    assert not is_cacheable(replace(s_ab, meta={"private_asset": True}), sha_a, sha_b)


def test_post_selection_cache_equivalence_dual_possession_and_corrupt_fallback(
    tmp_path: Path, monkeypatch
):
    import selecta.planner.choose as choose_mod

    engine = make_engine(f"sqlite:///{tmp_path / 'cache.sqlite'}")
    migrate.upgrade(engine)
    ws_a, ws_b = "ws-cache-a", "ws-cache-b"
    _setup_workspace(engine, ws_a, "u-a")
    _setup_workspace(engine, ws_b, "u-b")

    sha_a, sha_b = sha_for(11), sha_for(12)
    _add_asset(engine, ws_a, "ast-a1", sha_a)
    _add_asset(engine, ws_a, "ast-b1", sha_b)
    # Tenant B initially holds ONLY track A (missing track B)
    _add_asset(engine, ws_b, "ast-a2", sha_a)

    objects = _MemObjects()
    buckets = Buckets()
    a = song_info(1, 1, title="One", artist="A")
    b = song_info(2, 2, title="Two", artist="B")

    def synthetic_render(script, _cache):
        frames = int(0.25 * SAMPLE_RATE)
        t = np.linspace(0.0, 0.25, frames, endpoint=False, dtype=np.float32)
        wave = (0.25 * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)
        audio = np.stack([wave, wave], axis=1)
        return Rendered(script=script, audio=audio, a_dry=audio, b_dry=audio)

    audit_calls = 0

    def fake_audit(_rendered):
        nonlocal audit_calls
        audit_calls += 1
        return SimpleNamespace(passed=True, failures=[], checks=[])

    monkeypatch.setattr(choose_mod, "audit", fake_audit)

    # 1. Cold run in workspace A: renders fresh and publishes to tenant-free R2 key
    stats_cold: dict[str, int] = {}
    choice_cold = choose_transition(
        a,
        b,
        render_fn=make_cached_render_fn(
            engine=engine,
            workspace_id=ws_a,
            a_sha256=sha_a,
            b_sha256=sha_b,
            objects=objects,
            scratch_dir=tmp_path,
            buckets=buckets,
            base_render=synthetic_render,
            stats=stats_cold,
        ),
    )
    assert stats_cold["misses"] == 1 and stats_cold["published"] == 1
    assert not stats_cold.get("hits")
    # Ensure R2 key is tenant-free
    assert all(key.startswith("shared/seams/") for _bkt, key in objects.blobs)

    # 2. Warm run in workspace A: cache HIT with IDENTICAL choice & candidate
    stats_warm: dict[str, int] = {}
    choice_warm = choose_transition(
        a,
        b,
        render_fn=make_cached_render_fn(
            engine=engine,
            workspace_id=ws_a,
            a_sha256=sha_a,
            b_sha256=sha_b,
            objects=objects,
            scratch_dir=tmp_path,
            buckets=buckets,
            base_render=synthetic_render,
            stats=stats_warm,
        ),
    )
    assert stats_warm["hits"] == 1 and not stats_warm.get("misses")
    assert choice_warm.candidate == choice_cold.candidate
    assert choice_warm.fell_back == choice_cold.fell_back

    # 3. Workspace B missing track B -> dual possession DENIES cache hit!
    stats_b_denied: dict[str, int] = {}
    choose_transition(
        a,
        b,
        render_fn=make_cached_render_fn(
            engine=engine,
            workspace_id=ws_b,
            a_sha256=sha_a,
            b_sha256=sha_b,
            objects=objects,
            scratch_dir=tmp_path,
            buckets=buckets,
            base_render=synthetic_render,
            stats=stats_b_denied,
        ),
    )
    assert not stats_b_denied.get("hits") and stats_b_denied["misses"] == 1

    # 4. Workspace B uploads track B -> dual possession ALLOWS cache hit + audit recheck on bump
    _add_asset(engine, ws_b, "ast-b2", sha_b)
    stats_b_hit: dict[str, int] = {}
    before_audits = audit_calls
    choose_transition(
        a,
        b,
        render_fn=make_cached_render_fn(
            engine=engine,
            workspace_id=ws_b,
            a_sha256=sha_a,
            b_sha256=sha_b,
            objects=objects,
            scratch_dir=tmp_path,
            buckets=buckets,
            base_render=synthetic_render,
            current_audit_version=2,  # bumped audit version!
            stats=stats_b_hit,
        ),
    )
    assert stats_b_hit["hits"] == 1 and stats_b_hit["audit_rechecks"] == 1
    assert audit_calls == before_audits + 1

    # 5. Corrupt R2 object transparently falls back to fresh render
    only_key = next(iter(objects.blobs))
    objects.blobs[only_key] = b"corrupted-not-flac"
    stats_corrupt: dict[str, int] = {}
    choice_corrupt = choose_transition(
        a,
        b,
        render_fn=make_cached_render_fn(
            engine=engine,
            workspace_id=ws_a,
            a_sha256=sha_a,
            b_sha256=sha_b,
            objects=objects,
            scratch_dir=tmp_path,
            buckets=buckets,
            base_render=synthetic_render,
            stats=stats_corrupt,
        ),
    )
    assert stats_corrupt["corrupt_fallbacks"] == 1 and stats_corrupt["misses"] == 1
    assert choice_corrupt.candidate == choice_cold.candidate

    # 6. Refcount cleanup: soft-deleting track B in ws_a keeps shared seam while ws_b holds it
    with transaction(engine, ws_a) as conn:
        conn.execute(assets.update().where(assets.c.id == "ast-b1").values(deleted_at=10.0))
    with transaction(engine) as sys_conn:
        assert drop_unreferenced_seams(sys_conn, [sha_b]) == []
    # Soft-deleting track B in ws_b too drops the shared seam row and returns its R2 key!
    with transaction(engine, ws_b) as conn:
        conn.execute(assets.update().where(assets.c.id == "ast-b2").values(deleted_at=10.0))
    with transaction(engine) as sys_conn:
        orphaned = drop_unreferenced_seams(sys_conn, [sha_b])
    assert len(orphaned) == 1 and orphaned[0].startswith("shared/seams/")
    engine.dispose()


def test_lru_budget_eviction_removes_oldest_entries_first(tmp_path: Path):
    engine = make_engine(f"sqlite:///{tmp_path / 'lru.sqlite'}")
    migrate.upgrade(engine)
    objects = _MemObjects()
    buckets = Buckets()
    sha_a, sha_b = sha_for(21), sha_for(22)

    for idx in range(3):
        ck = hashlib.sha256(f"lru-{idx}".encode()).hexdigest()
        obj_key = shared_seam_key(ck)
        objects.blobs[(buckets.derived, obj_key)] = b"x" * 100
        publish_seam_render(
            engine, ck, sha_a, sha_b,
            object_key=obj_key, clip_sha256="a" * 64, byte_size=100, seconds=8.0,
        )
        with transaction(engine) as sys_conn:
            sys_conn.execute(
                sa.update(shared_seam_renders)
                .where(shared_seam_renders.c.cache_key == ck)
                .values(last_used_at=float(idx + 1))
            )

    evicted = evict_over_budget(engine, objects, buckets=buckets, max_bytes=150)
    assert evicted == 2
    with transaction(engine) as sys_conn:
        remaining = list(sys_conn.execute(sa.select(shared_seam_renders.c.cache_key)).scalars())
    assert remaining == [hashlib.sha256(b"lru-2").hexdigest()]
    engine.dispose()


def test_saved_mix_render_review_notice_wired_through_keep_seams_and_payload(tmp_path: Path):
    from selecta.cloud_brain import mixes_routes

    engine = make_engine(f"sqlite:///{tmp_path / 'reviews.sqlite'}")
    migrate.upgrade(engine)
    ws = new_id()
    _setup_workspace(engine, ws, "u-rev")
    store = EngineStore(engine, ws)

    song_ids: dict[int, int] = {}
    with transaction(engine, ws) as conn:
        for seed in (1, 2, 3):
            song_ids[seed] = int(
                conn.execute(
                    sa.insert(local_songs)
                    .values(
                        workspace_id=ws,
                        content_sha256=sha_for(seed),
                        title=f"Song {seed}",
                        artist=f"Artist {seed}",
                        duration_s=180.0,
                        created_at=1.0,
                        updated_at=1.0,
                    )
                    .returning(local_songs.c.id)
                ).scalar_one()
            )
        # Current mix has 1 -> 2
        conn.execute(
            queue.insert().values(
                [
                    {"workspace_id": ws, "position": 0, "song_id": song_ids[1]},
                    {"workspace_id": ws, "position": 1, "song_id": song_ids[2]},
                ]
            )
        )
        # Unrelated draft has 2 -> 3
        draft_id = int(
            conn.execute(
                drafts.insert()
                .values(
                    workspace_id=ws,
                    name="Unaffected Draft",
                    items=json.dumps([[song_ids[2], None, 0], [song_ids[3], None, 0]]),
                )
                .returning(drafts.c.id)
            ).scalar_one()
        )

    def _ready_item(digest: str, checksum: str) -> dict:
        return {
            "a_sha256": sha_for(1),
            "b_sha256": sha_for(2),
            "digest": digest,
            "row": {
                "attempt_id": None,
                "checksum": checksum,
                "provenance": {
                    "settings": {
                        "move": "bass_swap_blend",
                        "passed": True,
                        "cues": {"a_source_start": 140.0, "b_source_end": 16.0, "seconds": 16.0},
                    }
                },
            },
        }

    # 1. Initial render -> NO listening notice
    hosted_brain.keep_seams(engine, ws, [_ready_item("1" * 64, "a" * 64)])
    with store.read() as conn:
        cur = mixes_routes.payload(StoreMixes(conn, store), None)
        assert "render_review" not in cur

    # 2. Identical rerender / exact cache hit (same checksum) -> STILL no notice!
    hosted_brain.keep_seams(engine, ws, [_ready_item("2" * 64, "a" * 64)])
    with store.read() as conn:
        cur = mixes_routes.payload(StoreMixes(conn, store), None)
        assert "render_review" not in cur

    # 3. Rerender produces a DIFFERENT clip checksum -> triggers notice ONLY on affected mix
    hosted_brain.keep_seams(engine, ws, [_ready_item("3" * 64, "b" * 64)])
    with store.read() as conn:
        cur = mixes_routes.payload(StoreMixes(conn, store), None)
        unaffected = mixes_routes.payload(StoreMixes(conn, store), draft_id)
    assert cur["render_review"]["needs_listen_through"] is True
    assert cur["render_review"]["notice"] == mix_render_reviews.LISTEN_THROUGH_NOTICE
    assert cur["render_review"]["affected_transitions"] == [f"{song_ids[1]}>{song_ids[2]}"]
    assert "render_review" not in unaffected

    # 4. Acknowledging clears the notice cleanly
    with transaction(engine, ws) as conn:
        assert mix_render_reviews.acknowledge_mix_review(conn, ws, "current") == 1
    with store.read() as conn:
        cur_after = mixes_routes.payload(StoreMixes(conn, store), None)
    assert "render_review" not in cur_after
    engine.dispose()
