"""Helpers that test_cloud_uploads_completion.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import pytest

from selecta.persistence import transaction
from selecta.storage.objects import GiB
from selecta.storage.parts import PART_SIZE
from selecta.storage.ports import QuotaExceeded
from selecta.storage.uploads import (
    Uploads,
)
from selecta.usage import quota as real_quota
from support.cloud_storage_fakes import FakeS3, Limits, Quota

WS = "ws-a"


@pytest.fixture(name="fake")
def fixture_fake() -> FakeS3:
    return FakeS3()


@pytest.fixture(name="quota")
def fixture_quota() -> Quota:
    return Quota()


@pytest.fixture(name="uploads")
def fixture_uploads(fake, quota) -> Uploads:
    return Uploads(fake, quota=quota, limits=Limits(max_file_bytes=5 * GiB))


def complete(engine, uploads: Uploads, session_id: str):
    with transaction(engine, WS) as conn:
        return uploads.complete(conn, session_id, workspace_id=WS)


def planned_sizes(size: int) -> list[int]:
    count = -(-size // PART_SIZE)
    return [PART_SIZE] * (count - 1) + [size - PART_SIZE * (count - 1)]


class RealQuota:
    def reserve(self, conn, workspace_id, size, session_id):
        return real_quota.reserve(conn, workspace_id, size, session_id).id

    def reserve_many(self, conn, workspace_id, wanted):
        return [
            QuotaExceeded(workspace_id, size, found.usage.available_bytes, str(found))
            if isinstance(found, real_quota.QuotaExceeded) else found.id
            for found, (_session, size) in zip(
                real_quota.reserve_many(conn, workspace_id, wanted), wanted, strict=True)
        ]

    def commit(self, conn, reservation_id):
        real_quota.commit(conn, reservation_id)

    def renew(self, conn, reservation_id, until):
        real_quota.renew(conn, reservation_id, until)

    def revive(self, conn, reservation_id):
        real_quota.revive(conn, reservation_id)

    def release(self, conn, reservation_id):
        real_quota.release(conn, reservation_id)
