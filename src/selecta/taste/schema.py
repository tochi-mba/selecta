"""RLS-scoped tables for the Unified Taste Graph, Saved Room Presets, and Cloud Lucy memory.

All four tables carry `workspace_id` and enforce fail-closed PostgreSQL row-level security.
None store guest nicknames, guest IDs, or IP addresses.
"""

from __future__ import annotations

import sqlalchemy as sa

from selecta.local_media import schema as _catalogue  # noqa: F401
from selecta.persistence import Epoch, Id, metadata

LISTENING_EVENTS = ("complete", "skip")
MEMORY_KINDS = ("explicit", "inferred")


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


song_favourites = sa.Table(
    "song_favourites",
    metadata,
    sa.Column("workspace_id", Id, primary_key=True),
    sa.Column("song_id", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("created_at", Epoch, nullable=False),
    sa.ForeignKeyConstraint(
        ["workspace_id", "song_id"],
        ["local_songs.workspace_id", "local_songs.id"],
        name="fk_song_favourites_song",
        ondelete="CASCADE",
    ),
)

workspace_listening_events = sa.Table(
    "workspace_listening_events",
    metadata,
    sa.Column("id", Id, primary_key=True),
    sa.Column("workspace_id", Id, nullable=False, index=True),
    sa.Column("song_id", sa.Integer, nullable=False),
    sa.Column("event", sa.String(16), nullable=False),
    sa.Column("heard_seconds", sa.Float, nullable=False, server_default="0"),
    sa.Column("created_at", Epoch, nullable=False),
    sa.CheckConstraint(_one_of("event", LISTENING_EVENTS), name="ck_wle_event"),
    sa.ForeignKeyConstraint(
        ["workspace_id", "song_id"],
        ["local_songs.workspace_id", "local_songs.id"],
        name="fk_workspace_listening_events_song",
        ondelete="CASCADE",
    ),
    sa.Index("ix_wle_workspace_song_time", "workspace_id", "song_id", "created_at"),
    sa.Index("ix_wle_workspace_time", "workspace_id", "created_at"),
)

room_host_presets = sa.Table(
    "room_host_presets",
    metadata,
    sa.Column("id", Id, primary_key=True),
    sa.Column("workspace_id", Id, nullable=False, index=True),
    sa.Column("name", sa.String(48), nullable=False),
    sa.Column("settings", sa.JSON, nullable=False),
    sa.Column("created_at", Epoch, nullable=False),
    sa.Column("updated_at", Epoch, nullable=False),
    sa.UniqueConstraint("workspace_id", "name", name="uq_room_host_presets_name"),
)

lucy_cloud_memory = sa.Table(
    "lucy_cloud_memory",
    metadata,
    sa.Column("id", Id, primary_key=True),
    sa.Column("workspace_id", Id, nullable=False, index=True),
    sa.Column("kind", sa.String(16), nullable=False, server_default="explicit"),
    sa.Column("subject", sa.String(120), nullable=False),
    sa.Column("value", sa.Text, nullable=False),
    sa.Column("forgotten", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("created_at", Epoch, nullable=False),
    sa.Column("updated_at", Epoch, nullable=False),
    sa.CheckConstraint(_one_of("kind", MEMORY_KINDS), name="ck_lucy_cloud_memory_kind"),
    sa.Index("ix_lucy_cloud_memory_active", "workspace_id", "forgotten", "updated_at"),
)

ALL_TABLES = (
    song_favourites,
    workspace_listening_events,
    room_host_presets,
    lucy_cloud_memory,
)

__all__ = [
    "ALL_TABLES",
    "LISTENING_EVENTS",
    "MEMORY_KINDS",
    "lucy_cloud_memory",
    "room_host_presets",
    "song_favourites",
    "workspace_listening_events",
]
