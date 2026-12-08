"""Helpers that test_cloud_jobs_chaos.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import random

import pytest
import sqlalchemy as sa

from selecta.persistence import transaction
from selecta.work.errors import StaleLease
from selecta.work.ports import ArtifactOutput
from selecta.work.schema import job_attempts
from support.cloud_jobs import made_provenance


def _attempts(store, job_id: str) -> list:
    with transaction(store.engine) as connection:
        return connection.execute(
            sa.select(job_attempts).where(job_attempts.c.job_id == job_id)
        ).all()


def assert_fenced_out(store, claim) -> None:
    """A killed worker that comes back can neither renew nor publish."""
    with pytest.raises(StaleLease):
        store.heartbeat(claim.attempt_id, claim.fencing_token)
    with pytest.raises(StaleLease):
        store.complete(
            claim.attempt_id, claim.fencing_token, result={"zombie": True},
            artifacts=[_output(claim)],
        )


def _output(claim) -> ArtifactOutput:
    """What the attempt would publish: one analysis under its own attempt's prefix."""
    input_hash = claim.job.id.replace("-", "").ljust(64, "0")
    key = (f"w/{claim.job.workspace_id}/analysis/{input_hash}/attempts/{claim.attempt_id}/"
           "features.npz")
    return ArtifactOutput("analysis", input_hash, [key], checksum="c" * 64, size_bytes=10,
                          provenance=made_provenance("analysis"))


def _kill_part_way(store, claim, rng: random.Random) -> None:
    """Do some of the attempt, then stop calling: from the database's side, a kill -9."""
    how = rng.choice(["leased", "running", "progress"])
    if how != "leased":
        store.start(claim.attempt_id, claim.fencing_token)
    if how == "progress":
        store.heartbeat(claim.attempt_id, claim.fencing_token)
        store.progress(claim.attempt_id, claim.fencing_token, 0.5, 1.0)
