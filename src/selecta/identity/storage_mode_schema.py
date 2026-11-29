"""Durable workspace storage-mode migration tables (ADR-0455/0465/0489 amendment)."""

from __future__ import annotations

import sqlalchemy as sa

from selecta.persistence import Epoch, Id, metadata

MIGRATION_STATUSES = ("active", "completed", "superseded")
ITEM_STATES = (
    "pending",
    "leased",
    "uploading",
    "downloading",
    "verified",
    "failed",
    "waiting_device",
)


def _one_of(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


workspace_storage_migrations = sa.Table(
    "workspace_storage_migrations",
    metadata,
    sa.Column("id", Id, primary_key=True),
    sa.Column("workspace_id", Id, nullable=False, index=True),
    sa.Column("mode_revision", sa.BigInteger, nullable=False),
    sa.Column("target_mode", sa.String(16), nullable=False),
    sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'active'")),
    sa.Column("requested_by", Id, nullable=True),
    sa.Column("approval_kind", sa.String(32), nullable=True),
    sa.Column("created_at", Epoch, nullable=False),
    sa.Column("updated_at", Epoch, nullable=False),
    sa.Column("completed_at", Epoch, nullable=True),
    sa.CheckConstraint(_one_of("target_mode", ("device", "cloud")), name="target_mode"),
    sa.CheckConstraint(_one_of("status", MIGRATION_STATUSES), name="status"),
    sa.UniqueConstraint("workspace_id", "mode_revision", name="uq_storage_migration_rev"),
)

workspace_storage_migration_items = sa.Table(
    "workspace_storage_migration_items",
    metadata,
    sa.Column("id", Id, primary_key=True),
    sa.Column("workspace_id", Id, nullable=False, index=True),
    sa.Column("mode_revision", sa.BigInteger, nullable=False),
    sa.Column("song_id", sa.Integer, nullable=False),
    sa.Column("source_sha256", sa.String(64), nullable=False),
    sa.Column("audio_id", sa.String(67), nullable=True),
    sa.Column("state", sa.String(20), nullable=False, server_default=sa.text("'pending'")),
    sa.Column("owner_device_id", Id, nullable=True),
    sa.Column("lease_expires_at", Epoch, nullable=True),
    sa.Column("asset_id", Id, nullable=True),
    sa.Column("error_code", sa.String(64), nullable=True),
    sa.Column("updated_at", Epoch, nullable=False),
    sa.CheckConstraint(_one_of("state", ITEM_STATES), name="item_state"),
    sa.UniqueConstraint(
        "workspace_id", "mode_revision", "song_id", name="uq_storage_migration_item"
    ),
    sa.Index(
        "ix_storage_migration_items_ws_rev_state",
        "workspace_id",
        "mode_revision",
        "state",
    ),
)

ALL_TABLES = [workspace_storage_migrations, workspace_storage_migration_items]

__all__ = [
    "ALL_TABLES",
    "ITEM_STATES",
    "MIGRATION_STATUSES",
    "workspace_storage_migration_items",
    "workspace_storage_migrations",
]
