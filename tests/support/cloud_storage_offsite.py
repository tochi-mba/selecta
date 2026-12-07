"""Helpers that test_cloud_storage_offsite.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import sqlalchemy as sa

from selecta.persistence import transaction
from selecta.storage.keys import original_key
from selecta.storage.schema import assets
from selecta.usage import quota

WS = "ws-a"


OTHER = "ws-b"


BUCKET = "sel-tombstones"


T0 = 1_800_000_000.0


def add_asset(conn, workspace: str, asset_id: str, size: int) -> None:
    conn.execute(
        sa.insert(assets).values(
            id=asset_id,
            workspace_id=workspace,
            original_key=original_key(workspace, asset_id),
            size=size,
            sha256="a" * 64,
            format="mp3",
            created_at=T0,
        )
    )


def _commit_bytes(engine, workspace: str, size: int, session: str) -> None:
    with transaction(engine, workspace) as conn:
        quota.commit(conn, quota.reserve(conn, workspace, size, session).id)
