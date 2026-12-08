"""Helpers that test_hosted_seams_route.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import hashlib
import json

import numpy as np
import sqlalchemy as sa

from selecta import hosted_render
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, new_id, transaction
from selecta.storage.keys import derived_key, original_key
from selecta.storage.schema import assets
from selecta.work.schema import artifacts
from support.cloud_tenant_isolation import (
    fixture_world,  # noqa: F401
)

OTHER = b"alice's other song"


def _sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _catalogue(conn, workspace: str, sha256: str, title: str) -> int:
    now = db_now(conn)
    return int(conn.execute(sa.insert(local_songs).values(
        workspace_id=workspace, content_sha256=sha256, title=title, artist="Alice's Band",
        duration_s=180.0, created_at=now, updated_at=now).returning(local_songs.c.id)
    ).scalar_one())


def _artifact(conn, workspace: str, kind: str, digest: str, name: str, settings=None) -> str:
    key = derived_key(workspace, kind, digest, new_id(), name)
    now = db_now(conn)
    conn.execute(artifacts.insert().values(
        id=new_id(), workspace_id=workspace, kind=kind, input_hash=digest, keys=[key],
        checksum="e" * 64, size_bytes=10, provenance={"inputs": {"a": "x"},
                                                      "settings": settings or {}},
        created_at=now, last_used_at=now))
    return key


def _alice_pair(world, *, analysed: bool = True) -> dict:
    """Alice's upload and a second one, each a catalogue song (lossless at 44.1 kHz, so each
    plays as it is), analysed, and her analysis files readable."""
    alice = world["alice_ws"]
    first = _sha(b"alice's song")
    other_id = new_id()
    world["objects"].put(original_key(alice, other_id), OTHER)
    with transaction(world["engine"], alice) as conn:
        conn.execute(assets.insert().values(
            id=other_id, workspace_id=alice, original_key=original_key(alice, other_id),
            size=len(OTHER), sha256=_sha(OTHER), format="flac", duration_s=180.0,
            sample_rate=44_100, channels=2, created_at=db_now(conn)))
        a = _catalogue(conn, alice, first, "Private Song")
        b = _catalogue(conn, alice, _sha(OTHER), "Other Song")
        for digest in (first, _sha(OTHER)) if analysed else ():
            _artifact(conn, alice, "analysis", hosted_render.analysis_hash(digest),
                      "analysis.npz")

    def get_object(_bucket, key, destination):
        world["objects"].touched.append(key)
        np.savez(destination, summary=np.array(json.dumps({"lufs": -9.5, "peak_db": -0.3})))
        return destination

    world["objects"].get_object = get_object
    return {"a": a, "b": b, "a_sha": first, "b_sha": _sha(OTHER),
            "assets": (world["ids"]["asset_id"], other_id)}
