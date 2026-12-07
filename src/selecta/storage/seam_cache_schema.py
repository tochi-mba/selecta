"""Stateless cross-worker cache index for deterministic Cloud transition clips (Phase 6)."""

from __future__ import annotations

import sqlalchemy as sa

from selecta.persistence import metadata

# Possession-proof rule (ADR-0469 + Phase 6): `shared_seam_renders` holds ONLY deterministic
# machine-rendered transition audio references and raw numeric audit measurements derived from
# two verified original audio files `(a_sha256, b_sha256)` under a canonical resolved render spec
# and never anything a person typed, never any workspace_id, never full songs or private mixes.
# A workspace may only read a row after proving live server-verified possession of BOTH
# `a_sha256` AND `b_sha256` in its own `assets` table (`render.seam_cache.has_dual_possession`).
shared_seam_renders = sa.Table(
    "shared_seam_renders",
    metadata,
    sa.Column("cache_key", sa.String(64), primary_key=True),
    sa.Column("a_sha256", sa.String(64), nullable=False, index=True),
    sa.Column("b_sha256", sa.String(64), nullable=False, index=True),
    sa.Column("spec_version", sa.String(32), nullable=False),
    sa.Column("audit_version", sa.Integer, nullable=False),
    sa.Column("render_engine_version", sa.Integer, nullable=False),
    sa.Column("object_key", sa.String(512), nullable=False),
    sa.Column("clip_sha256", sa.String(64), nullable=False),
    sa.Column("byte_size", sa.BigInteger, nullable=False),
    sa.Column("seconds", sa.Float, nullable=False),
    sa.Column("audit_metrics_json", sa.JSON, nullable=True),
    sa.Column("last_used_at", sa.Float, nullable=False, index=True),
    sa.Column("created_at", sa.Float, nullable=False),
)

ALL_TABLES: tuple[sa.Table, ...] = (shared_seam_renders,)

__all__ = ["ALL_TABLES", "shared_seam_renders"]
