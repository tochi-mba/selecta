"""Clearing unfinished uploads together (`storage.clear_uploads_together`, T-20261129-96dc):
`POST /api/uploads/clear` lets each named upload go exactly as `DELETE /api/uploads/{id}` would,
in its own transaction, and names only the ones it let go."""

from __future__ import annotations

import pytest
from support.cloud_upload_api import HEADERS, ClosingS3, _cloud_app, _plan

from selecta import flags
from selecta.flags import guard
from selecta.usage import quota

THEIRS = HEADERS | {"X-Workspace-ID": "workspace-b"}


@pytest.fixture(autouse=True)
def _the_api_checks_uploads():
    """An upload is accepted by the API's own check here, so one can be finished."""
    flags.use("-storage.upload_check_worker")
    yield
    flags.use(None)


def _status(client, session_id: str, headers=HEADERS) -> str:
    return client.get(f"/api/uploads/{session_id}", headers=headers).json()["upload"]["status"]


def test_clearing_together_lets_each_go_and_leaves_what_it_may_not_touch(cloud_engine):
    objects = ClosingS3()
    with _cloud_app(cloud_engine, objects) as client:
        (finished,) = _plan(client, {"name": "kept.mp3", "size": 10})
        (upload_id,) = list(objects.uploads)
        objects.upload_part(upload_id, 1, data=b"y" * 10)
        done = finished["session"]["id"]
        assert client.post(f"/api/uploads/{done}/complete", headers=HEADERS).json()["status"] == (
            "accepted"
        )
        first, second = _plan(client, {"name": "a.mp3", "size": 10}, {"name": "b.mp3", "size": 10})
        (theirs,) = _plan(client, {"name": "theirs.mp3", "size": 10}, headers=THEIRS)
        ids = [first["session"]["id"], second["session"]["id"]]
        other = theirs["session"]["id"]

        answer = client.post("/api/uploads/clear", headers=HEADERS, json={
            "ids": [*ids, done, other, "missing-upload", "../not-an-id", ids[0]],
        })
        assert answer.status_code == 200, answer.text
        assert answer.json() == {"cleared": ids}
        assert [_status(client, item) for item in ids] == ["aborted", "aborted"]
        # a finished song is deleted from the library, never here; another account's is untouched
        assert _status(client, done) == "accepted"
        assert _status(client, other, THEIRS) == "uploading"
        assert [upload.key for upload in objects.uploads.values()] == [f"s/{other}/object"]
        # clearing again is harmless: both are already let go
        again = client.post("/api/uploads/clear", headers=HEADERS, json={"ids": ids})
        assert again.json() == {"cleared": ids}
    with cloud_engine.connect() as conn:
        assert quota.usage(conn, "workspace-a").reserved_bytes == 0
        assert quota.usage(conn, "workspace-b").reserved_bytes == 10


def test_one_request_names_at_most_fifty(cloud_engine):
    with _cloud_app(cloud_engine, ClosingS3()) as client:
        too_many = client.post("/api/uploads/clear", headers=HEADERS,
                               json={"ids": [f"up-{n}" for n in range(51)]})
        empty = client.post("/api/uploads/clear", headers=HEADERS, json={"ids": []})
    assert (too_many.status_code, empty.status_code) == (422, 422)


def test_with_the_flag_off_the_route_is_refused(cloud_engine):
    flags.use("-storage.upload_check_worker -storage.clear_uploads_together")
    client = _cloud_app(cloud_engine, ClosingS3())
    guard.install(client.app)
    with client:
        (planned,) = _plan(client, {"name": "a.mp3", "size": 10})
        session_id = planned["session"]["id"]
        refused = client.post("/api/uploads/clear", headers=HEADERS, json={"ids": [session_id]})
        assert refused.status_code == 403
        assert refused.json()["flag"] == "storage.clear_uploads_together"
        assert _status(client, session_id) == "uploading"
