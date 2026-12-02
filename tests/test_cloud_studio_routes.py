"""Cloud Stem Studio routes, R2 session caching, tenant isolation, and custom seam rendering."""

from __future__ import annotations

import hashlib
import io
import json

import numpy as np
import soundfile as sf
import sqlalchemy as sa
from test_cloud_tenant_isolation import ALICE, BOB, _auth, world  # noqa: F401

from selecta import flags, hosted_render, studio
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, new_id, transaction
from selecta.storage.keys import derived_key, original_key
from selecta.storage.schema import assets
from selecta.work.catalogue import CATALOGUE
from selecta.work.schema import artifacts, jobs
from selecta.workers import cloud as cloud_worker
from selecta.workers import engine_handlers, engine_studio

OTHER = b"alice's second studio song"


def _sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _flac_bytes(seconds: float = 0.5, freq: float = 220.0) -> bytes:
    rate = 44_100
    t = np.linspace(0.0, seconds, int(rate * seconds), endpoint=False)
    wave = (0.2 * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)
    stereo = np.stack([wave, wave], axis=1)
    buf = io.BytesIO()
    sf.write(buf, stereo, rate, format="FLAC", subtype="PCM_16")
    return buf.getvalue()


def _catalogue(conn, workspace: str, sha256: str, title: str) -> int:
    now = db_now(conn)
    return int(
        conn.execute(
            sa.insert(local_songs)
            .values(
                workspace_id=workspace,
                content_sha256=sha256,
                title=title,
                artist="Alice's Band",
                duration_s=180.0,
                created_at=now,
                updated_at=now,
            )
            .returning(local_songs.c.id)
        ).scalar_one()
    )


def _artifact(conn, workspace: str, kind: str, digest: str, name: str, settings=None) -> str:
    key = derived_key(workspace, kind, digest, new_id(), name)
    now = db_now(conn)
    conn.execute(
        artifacts.insert().values(
            id=new_id(),
            workspace_id=workspace,
            kind=kind,
            input_hash=digest,
            keys=[key],
            checksum="e" * 64,
            size_bytes=10,
            provenance={"inputs": {"a": "x"}, "settings": settings or {}},
            created_at=now,
            last_used_at=now,
        )
    )
    return key


def _setup_mix(world) -> dict:  # noqa: F811
    alice = world["alice_ws"]
    first_sha = _sha(b"alice's song")
    second_sha = _sha(OTHER)
    other_id = new_id()
    world["objects"].put(original_key(alice, other_id), OTHER)
    with transaction(world["engine"], alice) as conn:
        conn.execute(
            assets.insert().values(
                id=other_id,
                workspace_id=alice,
                original_key=original_key(alice, other_id),
                size=len(OTHER),
                sha256=second_sha,
                format="flac",
                duration_s=180.0,
                sample_rate=44_100,
                channels=2,
                created_at=db_now(conn),
            )
        )
        a_id = _catalogue(conn, alice, first_sha, "Song A")
        b_id = _catalogue(conn, alice, second_sha, "Song B")
        _artifact(conn, alice, "analysis", hosted_render.analysis_hash(first_sha), "analysis.npz")
        _artifact(conn, alice, "analysis", hosted_render.analysis_hash(second_sha), "analysis.npz")

    def get_object(_bucket, key, destination):
        world["objects"].touched.append(key)
        if key in world["objects"].data:
            destination.write_bytes(world["objects"].data[key])
            return destination
        np.savez(destination, summary=np.array(json.dumps({"lufs": -9.5, "peak_db": -0.3})))
        return destination

    world["objects"].get_object = get_object
    headers = _auth(ALICE)
    resp = world["client"].put(
        "/api/mix/order", headers=headers, json={"song_ids": [a_id, b_id], "name": "Studio Mix"}
    )
    assert resp.status_code == 200, resp.text
    return {"a_id": a_id, "b_id": b_id, "a_sha": first_sha, "b_sha": second_sha, "headers": headers}


def _seed_ready_studio(world, a_sha: str, b_sha: str) -> str:  # noqa: F811
    alice = world["alice_ws"]
    digest = engine_studio.session_hash(a_sha, b_sha)
    stems: dict[str, str] = {}
    flac = _flac_bytes(seconds=0.4)
    with transaction(world["engine"], alice) as conn:
        for name in engine_studio.STEM_NAMES:
            stem_key = _artifact(
                conn, alice, engine_studio.STEM_KIND, engine_studio.stem_hash(digest, name), name
            )
            world["objects"].put(stem_key, flac)
            stems[name] = stem_key
        meta = {
            "bars": 8,
            "cells": 8,
            "seconds": 0.4,
            "a_start": 10.0,
            "a_points": [10.0 + 0.05 * i for i in range(9)],
            "b_points": [0.0 + 0.05 * i for i in range(9)],
            "start_shape": studio.START_SHAPE,
            "session": digest,
            "stems": stems,
        }
        session_key = _artifact(
            conn, alice, engine_studio.SESSION_KIND, digest, engine_studio.SESSION_NAME
        )
        world["objects"].put(session_key, json.dumps(meta).encode("utf-8"))
    return digest


def test_studio_session_registered_in_worker_and_catalogue():
    assert "studio.session" in CATALOGUE
    assert "studio.session" in cloud_worker.ENGINE_JOBS
    assert "studio.session" in engine_handlers.handlers(ffmpeg="ffmpeg")


def test_cloud_studio_queues_then_serves_cached_stems_and_enforces_tenant_isolation(world):  # noqa: F811
    flags.use(
        "+cloud.brain +cloud.account_mixes +cloud.hosted_media "
        "+stem_studio +stem_studio.auto_arrange"
    )
    setup = _setup_mix(world)
    client = world["client"]
    # each request carries its own Idempotency-Key, or the second open replays the first answer

    # 1. Opening Studio before stems exist queues a studio.session job
    queued = client.post("/api/mix/1/studio", headers=_auth(ALICE))
    assert queued.status_code == 200, queued.text
    qdata = queued.json()
    assert qdata["status"] == "queued"
    assert len(qdata["key"]) == 64

    with transaction(world["engine"], world["alice_ws"]) as conn:
        job_rows = conn.execute(
            sa.select(jobs.c.type, jobs.c.state).where(
                jobs.c.workspace_id == world["alice_ws"], jobs.c.type == "studio.session"
            )
        ).all()
    assert len(job_rows) == 1

    # 2. Once cached in R2, POST /api/mix/1/studio returns ready + 8 signed URLs
    digest = _seed_ready_studio(world, setup["a_sha"], setup["b_sha"])
    assert qdata["key"] == digest
    ready = client.post("/api/mix/1/studio", headers=_auth(ALICE))
    assert ready.status_code == 200, ready.text
    rdata = ready.json()
    assert rdata["status"] == "ready", rdata
    assert rdata["key"] == digest
    assert rdata["bars"] == 8
    assert len(rdata["urls"]) == 8

    # 3. GET /api/studio/{key}/{side}/{lane} streams FLAC to Alice and 404 to Bob
    stem_resp = client.get(f"/api/studio/{digest}/a/vocals", headers=_auth(ALICE))
    assert stem_resp.status_code == 200
    assert stem_resp.headers["content-type"].startswith("audio/flac")
    assert len(stem_resp.content) > 100

    bob_resp = client.get(f"/api/studio/{digest}/a/vocals", headers=_auth(BOB))
    assert bob_resp.status_code == 404

    # 4. POST /api/mix/1/studio/use saves stem_studio + shape and enqueues seam.render
    custom_shape = {
        "a": {
            "vocals": [1, 1, 1, 1, 0, 0, 0, 0],
            "drums": [1, 1, 1, 1, 1, 0, 0, 0],
            "bass": [1, 1, 1, 0, 0, 0, 0, 0],
            "other": [1, 1, 1, 1, 0, 0, 0, 0],
        },
        "b": {
            "vocals": [0, 0, 0, 0, 1, 1, 1, 1],
            "drums": [0, 0, 1, 1, 1, 1, 1, 1],
            "bass": [0, 0, 0, 1, 1, 1, 1, 1],
            "other": [0, 0, 1, 1, 1, 1, 1, 1],
        },
    }
    used = client.post("/api/mix/1/studio/use", headers=_auth(ALICE), json={"shape": custom_shape})
    assert used.status_code == 200, used.text
    mix_data = used.json()
    assert mix_data["mix"][1]["seam"]["settings"]["move"] == "stem_studio"
    assert json.loads(mix_data["mix"][1]["seam"]["settings"]["shape"]) == custom_shape

    with transaction(world["engine"], world["alice_ws"]) as conn:
        seam_jobs = conn.execute(
            sa.select(jobs.c.input_ref).where(
                jobs.c.workspace_id == world["alice_ws"], jobs.c.type == "seam.render"
            )
        ).scalars().all()
    assert any(
        isinstance(ref, dict)
        and ref.get("style") == "stem_studio"
        and ref.get("shape") == custom_shape
        for ref in seam_jobs
    )
