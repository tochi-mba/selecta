"""Helpers that test_hosted_pairs.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import sqlalchemy as sa
from cloud_helpers import grant_hosted_media

from selecta import hosted_pairs, hosted_refresh, hosted_render
from selecta.admin.state import DbWorkControls
from selecta.business.weight import business_policy
from selecta.identity.schema import users, workspaces
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, make_engine, migrate, transaction
from selecta.scheduling.policy import Lane
from selecta.storage.artifacts import Buckets
from selecta.storage.keys import derived_key, original_key
from selecta.storage.schema import assets
from selecta.usage.schema import allowance_counters
from selecta.work import proxies
from selecta.work.cloud_ports import CloudJobEntitlements
from selecta.work.schema import artifacts, jobs
from selecta.work.store import JobStore

WS, USER = "ws-pairs", "user-pairs"


LOUD = {"a": (-9.5, -0.3), "b": (-12.0, -2.5), "c": (-15.0, -4.0), "d": (-8.0, -0.1)}


class Objects:
    """Signs a link per key, so an answer's links can be compared."""

    def presign_get(self, bucket, key, _ttl, *_rest, **_kw):
        return f"https://objects.test/{bucket}/{key}"


def sha(name: str) -> str:
    return hashlib.sha256(f"song {name}".encode()).hexdigest()


def asset(name: str) -> str:
    return f"asset-{name}"


def make_world(folder: Path, module=hosted_render):
    engine = make_engine(f"sqlite:///{folder / 'pairs.sqlite'}")
    migrate.upgrade(engine)
    with transaction(engine) as conn:
        conn.execute(users.insert().values(
            id=USER, auth_subject=f"auth|{USER}", email_verified=True, timezone="UTC",
            age_confirmed=True, created_at=0.0))
        conn.execute(workspaces.insert().values(
            id=WS, name="Mine", kind="personal", owner_user_id=USER, created_at=0.0))
    grant_hosted_media(engine)
    work = module.Work(JobStore(engine, business_policy(),
                                entitlements=CloudJobEntitlements(engine),
                                controls=DbWorkControls()))
    return engine, work


def add_song(engine, name: str, *, upload: bool = True, number: int = 1) -> int:
    """A catalogue song and, with `upload`, its upload (an MP3, so it needs a playback file)."""
    with transaction(engine, WS) as conn:
        if upload:
            conn.execute(assets.insert().values(
                id=asset(name), workspace_id=WS, original_key=original_key(WS, asset(name)),
                size=1000 + number, sha256=sha(name), format="mp3", duration_s=200.0,
                sample_rate=48_000, channels=2, created_at=float(number)))
        return int(conn.execute(sa.insert(local_songs).values(
            workspace_id=WS, content_sha256=sha(name), title=f"Song {name}",
            artist="Artist", duration_s=200.0, created_at=1.0, updated_at=1.0,
        ).returning(local_songs.c.id)).scalar_one())


def _artifact(conn, kind: str, input_hash: str, name: str, checksum: str, settings=None,
              versions=None):
    provenance = {"inputs": {"a": "x"}, "settings": settings or {}}
    if versions is not None:
        provenance["versions"] = versions
    conn.execute(artifacts.insert().values(
        id=f"art-{kind}-{input_hash[:12]}", workspace_id=WS, kind=kind, input_hash=input_hash,
        keys=[derived_key(WS, kind, input_hash, "att-1", name)], checksum=checksum,
        size_bytes=10, provenance=provenance, created_at=1.0, last_used_at=1.0))


def _finish(conn, kind: str, key: str, state: str, result=None, error_class=None):
    conn.execute(jobs.update().where(jobs.c.workspace_id == WS, jobs.c.type == kind,
                                     jobs.c.idempotency_key == key).values(
        state=state, result=result, error_class=error_class, error_detail="",
        finished_at=db_now(conn)))


def analysed(engine, *names: str) -> None:
    """Each song's analysis finished, its loudness in the job's result."""
    with transaction(engine, WS) as conn:
        for name in names:
            digest = hosted_render.analysis_hash(sha(name))
            # made by this code's analysis, so nothing asks for a refresh (`hosted_refresh`)
            _artifact(conn, "analysis", digest, "analysis.npz", "a" * 64,
                      versions=dict(hosted_refresh.CURRENT))
            lufs, peak = LOUD[name]
            _finish(conn, "analyse.song", digest, "succeeded",
                    {"lufs": lufs, "peak_db": peak, "bpm": 120.0, "camelot": "8A"})


def played(engine, *names: str) -> None:
    """Each song's lossless playback file made."""
    with transaction(engine, WS) as conn:
        for name in names:
            _, digest = proxies.identity(sha(name), proxies.PLAYBACK_RATE)
            _artifact(conn, "playback", digest, "playback.flac", f"{name}" * 64)


def seam_made(engine, digest: str, move: str, settings: dict | None = None) -> None:
    cues = {"a_source_start": 150.0, "b_source_end": 20.0, "seconds": 16.0}
    with transaction(engine, WS) as conn:
        _artifact(conn, "seam", digest, "seam.flac", "e" * 64,
                  {"cues": cues, "move": move, "passed": True, **(settings or {})})
        _finish(conn, "seam.render", f"hosted-seam:{digest}", "succeeded",
                {"move": move, "audit_passed": True, "fell_back": False, "checks": []})


def used(engine, kind: str) -> float:
    with transaction(engine, WS) as conn:
        return float(conn.execute(sa.select(sa.func.sum(allowance_counters.c.used)).where(
            allowance_counters.c.workspace_id == WS,
            allowance_counters.c.kind == kind)).scalar() or 0.0)


def ask(world, a="a", b="b", move="blend", lane=Lane.INTERACTIVE, **extra):
    return hosted_pairs.pair_state(world.engine, world.work, WS, world.ids[a], world.ids[b],
                                   move, lane, client=Objects(), buckets=Buckets(),
                                   created_by=USER, **extra)


def seam_jobs(engine) -> list:
    with engine.connect() as conn:
        return conn.execute(sa.select(jobs.c.idempotency_key, jobs.c.lane).where(
            jobs.c.type == "seam.render")).all()
