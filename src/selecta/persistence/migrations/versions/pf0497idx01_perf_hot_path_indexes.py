"""Add hot-path composite indexes for assets, uploads, taste events, and room requests.

Revision ID: pf0497idx01
Revises: lc0495pln01
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op

revision = "pf0497idx01"
down_revision = "lc0495pln01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_upload_sessions_workspace_created",
        "upload_sessions",
        ["workspace_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_assets_workspace_created_id",
        "assets",
        ["workspace_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_room_requests_guest_created",
        "room_requests",
        ["guest_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_room_requests_guest_created", table_name="room_requests")
    op.drop_index("ix_assets_workspace_created_id", table_name="assets")
    op.drop_index("ix_upload_sessions_workspace_created", table_name="upload_sessions")
