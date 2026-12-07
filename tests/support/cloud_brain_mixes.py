"""Helpers that test_cloud_brain_mixes.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from support.cloud_brain_routes import (
    fixture_cloud,  # noqa: F401
)


def _workspace(cloud) -> str:
    with cloud["engine"].connect() as connection:
        return connection.exec_driver_sql(
            "SELECT workspace_id FROM local_songs WHERE id = ?", (cloud["ids"][0],)
        ).scalar_one()
