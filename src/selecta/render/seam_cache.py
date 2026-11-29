"""Stateless Modal-compatible R2 cache for exact post-selection Cloud transition renders.

Architectural invariants:
1. Post-selection only: cache lookup runs strictly inside `render_fn` AFTER `choose_transition`
   has enumerated, scored, and chosen the exact `(candidate, TransitionScript)`. Zero weight
   or visibility inside candidate generation, ranking, variety, or repair decisions.
2. Dual-original possession proof: cross-workspace reads require live server-verified `assets`
   rows in the requesting workspace for BOTH `a_sha256` AND `b_sha256`.
3. Tenant-free R2 keys (`shared/seams/{cache_key}.flac`, `Bucket.DERIVED`) and zero workspace
   IDs stored in `shared_seam_renders`.
4. Corrupt or missing cached objects transparently fall back to fresh local rendering.
5. Audit-version changes trigger re-audit under current rules before acceptance.
6. Bounded storage budget (LRU via `last_used_at`) and cross-workspace refcount cleanup on
   physical asset deletion (`drop_unreferenced_seams`).
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError

from selecta.config import ANALYSIS_VERSION, SAMPLE_RATE
from selecta.persistence import db_now, transaction
from selecta.render.cache_key import (
    AUDIT_VERSION,
    CACHE_SPEC_VERSION,
    is_cacheable,
    seam_cache_key,
)
from selecta.render.engine import Rendered, SongCache, render
from selecta.render.script import TransitionScript
from selecta.seam_kinds import RENDER_VERSION
from selecta.storage.artifacts import DEFAULT_BUCKETS, Buckets
from selecta.storage.keys import Bucket, shared_seam_key, validate_key, workspace_of
from selecta.storage.objects import ObjectClient, R2Error
from selecta.storage.schema import assets
from selecta.storage.seam_cache_schema import shared_seam_renders

log = logging.getLogger(__name__)
DEFAULT_MAX_CACHE_BYTES = 50 * 1024 * 1024 * 1024  # 50 GiB bounded R2 cache budget


@dataclass(frozen=True)
class CachedSeamRecord:
    cache_key: str
    a_sha256: str
    b_sha256: str
    object_key: str
    clip_sha256: str
    byte_size: int
    seconds: float
    audit_version: int
    render_engine_version: int
    audit_metrics: dict[str, Any] | None
    needs_audit_recheck: bool


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def has_dual_possession(
    conn: Connection, workspace_id: str, a_sha256: str, b_sha256: str
) -> bool:
    """True iff `workspace_id` holds live server-verified `assets` for BOTH originals."""
    wanted = {a_sha256.lower(), b_sha256.lower()}
    found = set(
        conn.execute(
            sa.select(assets.c.sha256).where(
                assets.c.workspace_id == workspace_id,
                assets.c.deleted_at.is_(None),
                assets.c.sha256.in_(list(wanted)),
            )
        ).scalars()
    )
    return {sha.lower() for sha in found} >= wanted


def lookup_seam_render(
    engine: Engine,
    workspace_id: str,
    cache_key: str,
    a_sha256: str,
    b_sha256: str,
    *,
    current_audit_version: int = AUDIT_VERSION,
) -> CachedSeamRecord | None:
    """Dual-possession-gated lookup of a cached transition clip by exact `cache_key`."""
    a_norm, b_norm = a_sha256.lower(), b_sha256.lower()
    with transaction(engine, workspace_id) as tenant_conn:
        if not has_dual_possession(tenant_conn, workspace_id, a_norm, b_norm):
            return None
    with transaction(engine) as sys_conn:
        row = sys_conn.execute(
            sa.select(shared_seam_renders).where(shared_seam_renders.c.cache_key == cache_key)
        ).mappings().first()
        if row is None:
            return None
        if row["a_sha256"] != a_norm or row["b_sha256"] != b_norm:
            return None
        key = str(row["object_key"])
        try:
            if validate_key(key) is not Bucket.DERIVED or workspace_of(key) is not None:
                return None
        except ValueError:
            return None
        now = float(db_now(sys_conn))
        if now - float(row["last_used_at"] or 0.0) >= 60.0:
            sys_conn.execute(
                sa.update(shared_seam_renders)
                .where(shared_seam_renders.c.cache_key == cache_key)
                .values(last_used_at=now)
            )
        return CachedSeamRecord(
            cache_key=cache_key,
            a_sha256=a_norm,
            b_sha256=b_norm,
            object_key=key,
            clip_sha256=str(row["clip_sha256"]),
            byte_size=int(row["byte_size"]),
            seconds=float(row["seconds"]),
            audit_version=int(row["audit_version"]),
            render_engine_version=int(row["render_engine_version"]),
            audit_metrics=dict(row["audit_metrics_json"])
            if isinstance(row["audit_metrics_json"], dict)
            else None,
            needs_audit_recheck=int(row["audit_version"]) != int(current_audit_version),
        )


def publish_seam_render(
    engine: Engine,
    cache_key: str,
    a_sha256: str,
    b_sha256: str,
    *,
    object_key: str,
    clip_sha256: str,
    byte_size: int,
    seconds: float,
    spec_version: str = CACHE_SPEC_VERSION,
    audit_version: int = AUDIT_VERSION,
    render_engine_version: int = RENDER_VERSION,
    audit_metrics: dict[str, Any] | None = None,
) -> None:
    """Publish a tenant-free cached seam render row (idempotent under concurrent workers)."""
    expected = shared_seam_key(cache_key)
    if object_key != expected or workspace_of(object_key) is not None:
        raise ValueError(f"Shared seam object key must be {expected!r}, got {object_key!r}")
    a_norm, b_norm = a_sha256.lower(), b_sha256.lower()
    with transaction(engine) as sys_conn:
        now = float(db_now(sys_conn))
        try:
            with sys_conn.begin_nested():
                sys_conn.execute(
                    shared_seam_renders.insert().values(
                        cache_key=cache_key,
                        a_sha256=a_norm,
                        b_sha256=b_norm,
                        spec_version=spec_version,
                        audit_version=int(audit_version),
                        render_engine_version=int(render_engine_version),
                        object_key=object_key,
                        clip_sha256=clip_sha256.lower(),
                        byte_size=int(byte_size),
                        seconds=float(seconds),
                        audit_metrics_json=audit_metrics,
                        last_used_at=now,
                        created_at=now,
                    )
                )
        except IntegrityError:
            sys_conn.execute(
                sa.update(shared_seam_renders)
                .where(shared_seam_renders.c.cache_key == cache_key)
                .values(
                    last_used_at=now,
                    audit_version=int(audit_version),
                    audit_metrics_json=audit_metrics,
                )
            )


def drop_unreferenced_seams(sys_conn: Connection, shas: list[str] | set[str]) -> list[str]:
    """Delete `shared_seam_renders` rows referencing any SHA with 0 live holders across all
    workspaces. MUST run in platform/system context (outside workspace RLS). Returns the
    removed R2 `object_key`s so the caller can delete them from `Bucket.DERIVED`."""
    unique = sorted({sha.lower() for sha in shas if sha})
    if not unique:
        return []
    still_live = {
        str(sha).lower()
        for sha in sys_conn.execute(
            sa.select(assets.c.sha256).where(
                assets.c.deleted_at.is_(None),
                assets.c.sha256.in_(unique),
            )
        ).scalars()
    }
    orphaned = [sha for sha in unique if sha not in still_live]
    if not orphaned:
        return []
    cond = sa.or_(
        shared_seam_renders.c.a_sha256.in_(orphaned),
        shared_seam_renders.c.b_sha256.in_(orphaned),
    )
    rows = sys_conn.execute(
        sa.select(shared_seam_renders.c.cache_key, shared_seam_renders.c.object_key).where(cond)
    ).all()
    if not rows:
        return []
    keys = [str(r.cache_key) for r in rows]
    obj_keys = [str(r.object_key) for r in rows]
    sys_conn.execute(
        shared_seam_renders.delete().where(shared_seam_renders.c.cache_key.in_(keys))
    )
    return obj_keys


def evict_over_budget(
    engine: Engine,
    objects: ObjectClient,
    *,
    buckets: Buckets = DEFAULT_BUCKETS,
    max_bytes: int = DEFAULT_MAX_CACHE_BYTES,
) -> int:
    """Enforce bounded R2 cache size via LRU eviction (`last_used_at` ascending)."""
    evicted = 0
    with transaction(engine) as sys_conn:
        total = int(
            sys_conn.execute(
                sa.select(sa.func.coalesce(sa.func.sum(shared_seam_renders.c.byte_size), 0))
            ).scalar_one()
        )
        if total <= max_bytes:
            return 0
        excess = total - max_bytes
        rows = sys_conn.execute(
            sa.select(
                shared_seam_renders.c.cache_key,
                shared_seam_renders.c.object_key,
                shared_seam_renders.c.byte_size,
            ).order_by(shared_seam_renders.c.last_used_at.asc())
        ).all()
        drop_keys: list[str] = []
        drop_objs: list[str] = []
        freed = 0
        for row in rows:
            drop_keys.append(str(row.cache_key))
            drop_objs.append(str(row.object_key))
            freed += int(row.byte_size)
            if freed >= excess:
                break
        if drop_objs:
            objects.delete_objects(buckets.derived, drop_objs)
            sys_conn.execute(
                shared_seam_renders.delete().where(
                    shared_seam_renders.c.cache_key.in_(drop_keys)
                )
            )
            evicted = len(drop_keys)
    return evicted


def make_cached_render_fn(
    *,
    engine: Engine,
    workspace_id: str,
    a_sha256: str,
    b_sha256: str,
    objects: ObjectClient,
    scratch_dir: Path,
    buckets: Buckets = DEFAULT_BUCKETS,
    base_render=render,
    current_audit_version: int = AUDIT_VERSION,
    stats: dict[str, int] | None = None,
):
    """Build a post-selection `render_fn(script, cache)` hook for `choose_transition`.

    Never influences candidate generation, ranking, variety, or repair. On a verified dual-
    possession hit, returns the cached audio for `choose_transition` to audit under current
    rules. On miss or corrupt/missing object, renders fresh and publishes to R2 + index.
    """
    counters = stats if stats is not None else {}

    def _bump(name: str) -> None:
        counters[name] = counters.get(name, 0) + 1

    def cached_render(script: TransitionScript, cache: SongCache) -> Rendered:
        if not is_cacheable(script, a_sha256, b_sha256):
            _bump("bypass")
            return base_render(script, cache)
        key = seam_cache_key(
            a_sha256,
            b_sha256,
            script,
            sample_rate=SAMPLE_RATE,
            render_version=RENDER_VERSION,
            analysis_version=ANALYSIS_VERSION,
        )
        hit = lookup_seam_render(
            engine,
            workspace_id,
            key,
            a_sha256,
            b_sha256,
            current_audit_version=current_audit_version,
        )
        if hit is not None:
            local_path = scratch_dir / f"cache-{key[:16]}.flac"
            try:
                objects.get_object(buckets.derived, hit.object_key, local_path)
                actual_sha = _sha256_file(local_path)
                if actual_sha == hit.clip_sha256:
                    audio, sr = sf.read(local_path, dtype="float32", always_2d=True)
                    if sr == SAMPLE_RATE and audio.size > 0:
                        _bump("hits")
                        if hit.needs_audit_recheck:
                            _bump("audit_rechecks")
                        return Rendered(
                            script=script,
                            audio=audio,
                            a_dry=np.zeros_like(audio),
                            b_dry=np.zeros_like(audio),
                        )
                log.warning("Corrupt shared seam cache object %s; falling back to render", key)
                _bump("corrupt_fallbacks")
            except (R2Error, OSError, RuntimeError, ValueError):
                log.warning("Unreadable shared seam cache object %s; falling back to render", key)
                _bump("corrupt_fallbacks")

        _bump("misses")
        rendered = base_render(script, cache)
        out_path = scratch_dir / f"publish-{key[:16]}.flac"
        try:
            sf.write(out_path, rendered.audio, SAMPLE_RATE, subtype="PCM_24")
            clip_sha = _sha256_file(out_path)
            size = out_path.stat().st_size
            obj_key = shared_seam_key(key)
            objects.put_object(buckets.derived, obj_key, out_path, content_type="audio/flac")
            publish_seam_render(
                engine,
                key,
                a_sha256,
                b_sha256,
                object_key=obj_key,
                clip_sha256=clip_sha,
                byte_size=size,
                seconds=rendered.seconds,
                audit_version=current_audit_version,
                render_engine_version=RENDER_VERSION,
            )
            _bump("published")
        except (R2Error, OSError, RuntimeError, ValueError, sa.exc.SQLAlchemyError):
            log.exception("Failed publishing shared seam cache object %s", key)
        return rendered

    return cached_render


__all__ = [
    "CachedSeamRecord",
    "DEFAULT_MAX_CACHE_BYTES",
    "drop_unreferenced_seams",
    "evict_over_budget",
    "has_dual_possession",
    "lookup_seam_render",
    "make_cached_render_fn",
    "publish_seam_render",
]
