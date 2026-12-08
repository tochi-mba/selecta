"""Helpers that test_cloud_upload_api.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import hashlib
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from selecta.identity.tokens import Claims
from selecta.storage.api import install_routes
from selecta.storage.uploads import Probe
from support.cloud_storage_fakes import FakeS3


@pytest.fixture(autouse=True, name="_the_api_checks_uploads")
def fixture_the_api_checks_uploads():
    """These tests cover the API's own check (`storage.upload_check_worker` off);
    `test_upload_check_worker.py` covers a worker's."""
    from selecta import flags

    flags.use("-storage.upload_check_worker")


HEADERS = {"Authorization": "Bearer test"}


class ClosingS3(FakeS3):
    def __init__(self) -> None:
        super().__init__()
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


def _good_probe(path, _known=None):
    return Probe(
        "mp3", 90.0, 44_100, 2, hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_size
    )


def _cloud_app(engine, objects, probe=_good_probe):
    def claims():
        return Claims("user-test", 1_000, 10_000, email="a@example.test", email_verified=True)

    def principal(_engine, _claims, workspace_id=None):
        return SimpleNamespace(workspace=SimpleNamespace(id=workspace_id or "workspace-a"))

    app = FastAPI()
    install_routes(
        app,
        engine=engine,
        current_claims=claims,
        principal_for=principal,
        object_client_factory=lambda: objects,
        probe=probe,
    )
    return TestClient(app)


def _plan(client, *files, headers=HEADERS):
    response = client.post("/api/uploads/plan", headers=headers, json={"files": list(files)})
    assert response.status_code == 201, response.text
    return response.json()["uploads"]


def _send(objects: FakeS3, data: bytes) -> None:
    (upload_id,) = list(objects.uploads)
    objects.upload_part(upload_id, 1, data=data)


def _wav(path: Path, seconds: int = 1) -> Path:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(44_100)
        handle.writeframes(b"\0\0\0\0" * 44_100 * seconds)
    return path
