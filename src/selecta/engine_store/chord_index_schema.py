"""Compact chord-delta signatures for O(N) harmonic discovery without LRU cache deadlocks."""

from __future__ import annotations

import sqlalchemy as sa

from selecta.local_media import schema as _catalogue  # noqa: F401
from selecta.persistence import Id, metadata

song_chord_signatures = sa.Table(
    "song_chord_signatures",
    metadata,
    sa.Column("workspace_id", Id, primary_key=True),
    sa.Column("song_id", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("stamp", sa.String(80), nullable=False),
    sa.Column("bpm", sa.Float, nullable=True),
    sa.Column("beats_per_bar", sa.Integer, nullable=True),
    sa.Column("bar_count", sa.Integer, nullable=False, server_default="0"),
    sa.Column("buckets", sa.Text, nullable=False, server_default="[]"),
    sa.Column("updated_at", sa.Float, nullable=False, server_default="0"),
    sa.ForeignKeyConstraint(
        ["workspace_id", "song_id"],
        ["local_songs.workspace_id", "local_songs.id"],
        name="fk_song_chord_signatures_song",
        ondelete="CASCADE",
    ),
)

ALL_TABLES = (song_chord_signatures,)

__all__ = ["ALL_TABLES", "song_chord_signatures"]
