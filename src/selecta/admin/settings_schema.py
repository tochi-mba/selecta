"""Tables for what staff configure from the console (doc 07b, T-20261124-22ca, -a859, -c58a).

- `account_limits`: one account's own limit for an allowance or its storage, set by staff with a
  reason. A row is ended, never deleted, so the history stays; the newest live row of a kind wins
  over the plan's number (`admin.account_limits`). Tenant data: the migration gives the table the
  forced workspace policy, and account erasure removes its rows with the workspace.
- `platform_settings`: every value a console-wide setting has had, newest first; the newest row
  of a key is its value now, and rolling back writes an older value again as a new row
  (`admin.platform_settings`).
- `staff_segments`: a saved list of accounts or a saved filter, for bulk configuration
  (`admin.segments`). Holds workspace ids and filter terms, never customer content.

`actor` and `ended_by` name the staff member; erasing a staff account anonymizes them
(`identity.deletion_effects`).
"""

from __future__ import annotations

import sqlalchemy as sa

from selecta.admin.schema import JSONColumn
from selecta.persistence import Epoch, Id, metadata

account_limits = sa.Table(
    "account_limits",
    metadata,
    sa.Column("workspace_id", Id, primary_key=True),
    sa.Column("id", Id, primary_key=True),
    sa.Column("kind", sa.String(64), nullable=False),
    sa.Column("value", sa.Float, nullable=False),
    sa.Column("reason", sa.Text, nullable=False),
    sa.Column("actor", sa.String(256), nullable=False),
    sa.Column("created_at", Epoch, nullable=False),
    sa.Column("ended_at", Epoch),
    sa.Column("ended_by", sa.String(256)),
    sa.Index("ix_account_limits_workspace_kind", "workspace_id", "kind"),
)

platform_settings = sa.Table(
    "platform_settings",
    metadata,
    sa.Column("id", Id, primary_key=True),
    sa.Column("key", sa.String(128), nullable=False, index=True),
    sa.Column("value", JSONColumn, nullable=False),
    sa.Column("reason", sa.Text, nullable=False),
    sa.Column("actor", sa.String(256), nullable=False),
    sa.Column("created_at", Epoch, nullable=False),
)

staff_segments = sa.Table(
    "staff_segments",
    metadata,
    sa.Column("id", Id, primary_key=True),
    sa.Column("name", sa.String(120), nullable=False),
    sa.Column("definition", JSONColumn, nullable=False),
    sa.Column("actor", sa.String(256), nullable=False),
    sa.Column("created_at", Epoch, nullable=False),
    sa.Column("archived_at", Epoch),
)

ALL_TABLES = (account_limits, platform_settings, staff_segments)
TENANT_TABLES = ("account_limits",)

__all__ = ["ALL_TABLES", "TENANT_TABLES", "account_limits", "platform_settings", "staff_segments"]
