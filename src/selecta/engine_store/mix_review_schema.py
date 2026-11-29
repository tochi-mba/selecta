"""Tenant-isolated table for saved-mix render review & listening notices (Phase 6)."""

from __future__ import annotations

import sqlalchemy as sa

from selecta.persistence import Id, metadata

mix_render_reviews = sa.Table(
    "mix_render_reviews",
    metadata,
    sa.Column("workspace_id", Id, primary_key=True),
    # "current" or "draft:{draft_id}"
    sa.Column("mix_key", sa.String(64), primary_key=True),
    # "{a_song_id}>{b_song_id}" matching Studio selection keys
    sa.Column("pair_key", sa.String(80), primary_key=True),
    sa.Column("accepted_digest", sa.String(64), nullable=False),
    sa.Column("latest_digest", sa.String(64), nullable=False),
    sa.Column("needs_listen_through", sa.Boolean, nullable=False, server_default=sa.text("false")),
    sa.Column("accepted_at", sa.Float, nullable=False),
    sa.Column("updated_at", sa.Float, nullable=False),
)

ALL_TABLES: tuple[sa.Table, ...] = (mix_render_reviews,)

__all__ = ["ALL_TABLES", "mix_render_reviews"]
