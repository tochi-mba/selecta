"""Helpers that test_hosted_stuck_jobs.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import hashlib

import pytest
from cloud_helpers import grant_hosted_media

from selecta import hosted_render
from selecta.admin.state import DbWorkControls
from selecta.business.weight import business_policy
from selecta.identity.schema import users, workspaces
from selecta.persistence import db_now, make_engine, migrate, new_id, transaction
from selecta.storage.keys import original_key
from selecta.storage.schema import assets
from selecta.work.cloud_ports import CloudJobEntitlements
from selecta.work.schema import jobs
from selecta.work.store import JobStore


@pytest.fixture(name="hosted")
def fixture_hosted(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'stuck.sqlite'}")
    migrate.upgrade(engine)
    workspace, user = new_id(), new_id()
    with transaction(engine) as conn:
        conn.execute(users.insert().values(
            id=user, auth_subject=f"auth|{user}", email_verified=True, timezone="UTC",
            age_confirmed=True, created_at=0.0))
        conn.execute(workspaces.insert().values(
            id=workspace, name="Mine", kind="personal", owner_user_id=user, created_at=0.0))
    grant_hosted_media(engine)
    work = hosted_render.Work(JobStore(engine, business_policy(),
                                       entitlements=CloudJobEntitlements(engine),
                                       controls=DbWorkControls()))
    yield engine, work, workspace
    engine.dispose()


def song(engine, workspace: str, body: bytes) -> dict:
    asset_id = new_id()
    with transaction(engine, workspace) as conn:
        conn.execute(assets.insert().values(
            id=asset_id, workspace_id=workspace, original_key=original_key(workspace, asset_id),
            size=len(body), sha256=hashlib.sha256(body).hexdigest(), format="mp3",
            duration_s=180.0, sample_rate=44_100, channels=2, created_at=db_now(conn)))
    return {"id": asset_id, "sha256": hashlib.sha256(body).hexdigest()}


def finish(engine, job_id: str, state: str, error_class: str | None = None, detail: str = ""):
    with transaction(engine) as conn:
        conn.execute(jobs.update().where(jobs.c.id == job_id).values(
            state=state, error_class=error_class, error_detail=detail,
            finished_at=db_now(conn)))
