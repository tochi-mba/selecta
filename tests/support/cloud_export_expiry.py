"""Helpers that test_cloud_export_expiry.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import hashlib

from selecta.persistence import new_id
from selecta.storage import export_expiry
from selecta.work.provenance import build
from selecta.work.schema import artifacts

NOW = 1_800_000_000.0


DAY = export_expiry.DAY_S


MB = 1_000_000


def _export(
    conn, workspace: str, age_days: float, size: int = 5 * MB, *, charged: bool = True
) -> str:
    artifact_id = new_id()
    input_hash = hashlib.sha256(artifact_id.encode()).hexdigest()
    conn.execute(
        artifacts.insert().values(
            id=artifact_id,
            workspace_id=workspace,
            kind="export",
            input_hash=input_hash,
            keys=[f"w/{workspace}/export/{input_hash}/attempts/{artifact_id}/mix.flac"],
            checksum="c" * 64,
            size_bytes=size,
            provenance=build({"songs": ["a" * 64]}, {"export": 1}),
            created_at=NOW - age_days * DAY,
            last_used_at=NOW,
        )
    )
    if charged:  # as publishing an export does: kept exports count against storage
        export_expiry.charge_export(conn, workspace, artifact_id, size)
    return artifact_id
