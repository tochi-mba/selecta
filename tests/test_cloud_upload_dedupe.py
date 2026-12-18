"""Song-level upload deduplication across Plan, Preview, and Catalogue Registration."""

from __future__ import annotations

import hashlib

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from support.cloud_storage_fakes import FakeS3, Limits
from support.cloud_upload_api import HEADERS, fixture_the_api_checks_uploads  # noqa: F401

from selecta import flags
from selecta.billing.plans import plan_for
from selecta.identity.tokens import Claims
from selecta.local_media import store
from selecta.local_media.schema import local_songs
from selecta.persistence import db_now, transaction
from selecta.storage import personal_rights, upload_preview
from selecta.storage.api import install_routes
from selecta.storage.uploads import Probe
from selecta.usage import quota

A, B = "ws-dedupe-a", "ws-dedupe-b"


def _sha(label: str) -> str:
    return hashlib.sha256(label.encode()).hexdigest()


_TAGS_BY_SHA: dict[str, dict[str, str]] = {}


def _probe(path, _known=None):
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    return Probe(
        "flac" if path.suffix == ".flac" else "mp3",
        200.0,
        44_100,
        2,
        sha,
        len(data),
        tags=_TAGS_BY_SHA.get(sha),
    )


@pytest.fixture
def upload_world(cloud_engine):
    flags.use("-storage.upload_check_worker +storage.upload_identity")
    for ws in (A, B):
        with transaction(cloud_engine, ws) as conn:
            quota.set_limit(conn, ws, plan_for("free"))
            personal_rights.record(conn, ws, "user-test", now=db_now(conn))
    objects = FakeS3()

    def claims():
        return Claims("user-test", 1_000, 10_000, email="a@example.test", email_verified=True)

    def principal_for(_engine, _request, _claims):
        class _P:
            workspace = type("_W", (), {"id": A})()
            user = type("_U", (), {"id": "user-test"})()

        return _P()

    app = FastAPI()
    install_routes(
        app,
        engine=cloud_engine,
        current_claims=claims,
        principal_for=principal_for,
        object_client_factory=lambda: objects,
        probe=_probe,
    )
    upload_preview.install(
        app,
        engine=cloud_engine,
        current_claims=claims,
        workspace=lambda _req, _cl: A,
        refuse_if_restricted=lambda _ws: None,
        limits=Limits(),
    )
    yield TestClient(app), cloud_engine, objects
    flags.use(None)


def _upload_file(client: TestClient, objects: FakeS3, name: str, payload: bytes, **extra):
    sha = hashlib.sha256(payload).hexdigest()
    if "title" in extra or "artist" in extra:
        _TAGS_BY_SHA[sha] = {
            k: str(extra[k]) for k in ("title", "artist") if extra.get(k) is not None
        }
    plan = client.post(
        "/api/uploads/plan",
        headers=HEADERS,
        json={"files": [{"name": name, "size": len(payload), "sha256": sha, **extra}]},
    )
    assert plan.status_code == 201, plan.text
    entry = plan.json()["uploads"][0]
    assert entry["session"] is not None
    sid = entry["session"]["id"]
    upload_id = list(objects.uploads)[-1]
    objects.upload_part(upload_id, 1, data=payload)
    done = client.post(f"/api/uploads/{sid}/complete", headers=HEADERS)
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "accepted"
    return entry


def test_plan_flags_song_duplicates_across_formats_casing_and_swapped_artists(upload_world):
    client, _engine, objects = upload_world
    _upload_file(client, objects, "01. Burna Boy & Shallipopi - Laho II.mp3", b"mp3-bytes-laho")

    # Different bytes (FLAC), swapped artist order, uppercase, track prefix
    plan = client.post(
        "/api/uploads/plan",
        headers=HEADERS,
        json={
            "files": [
                {
                    "name": "077 Shallipopi & Burna Boy - Laho II.flac",
                    "size": 2048,
                    "sha256": _sha("flac-bytes-laho"),
                    "title": "LAHO II (Official Audio)",
                    "artist": "SHALLIPOPI & BURNA BOY",
                },
                {
                    "name": "song.mp3",
                    "size": 1024,
                    "sha256": _sha("generic-name-bytes"),
                },
            ]
        },
    )
    assert plan.status_code == 201
    first, second = plan.json()["uploads"]
    assert first["duplicate_of"] is not None
    # Generic filename without artist must never false-positive
    assert second["duplicate_of"] is None


def test_clean_upload_upgrades_earlier_mixed_cloud_copy_and_promotes_primary(upload_world):
    client, engine, objects = upload_world
    _upload_file(
        client,
        objects,
        "1 30 Active (Mixed).flac",
        b"mixed-active-bytes",
        title="Active (Mixed)",
        artist="Asake & Travis Scott",
    )

    # Uploading the clean studio track must NOT be flagged duplicate_of the (Mixed) cut
    plan = client.post(
        "/api/uploads/plan",
        headers=HEADERS,
        json={
            "files": [
                {
                    "name": "039. Asake - Active.mp3",
                    "size": 1024,
                    "sha256": _sha("clean-active-bytes"),
                    "title": "Active",
                    "artist": "ASAKE",
                }
            ]
        },
    )
    assert plan.status_code == 201
    assert plan.json()["uploads"][0]["duplicate_of"] is None

    # Uploading a second (Mixed) copy IS flagged as duplicate_of
    plan_mixed = client.post(
        "/api/uploads/plan",
        headers=HEADERS,
        json={
            "files": [
                {
                    "name": "Asake - Active (Mixed).mp3",
                    "size": 1024,
                    "sha256": _sha("another-mixed-active"),
                }
            ]
        },
    )
    assert plan_mixed.status_code == 201
    assert plan_mixed.json()["uploads"][0]["duplicate_of"] is not None

    # Completing the clean upload promotes it to primary over the earlier (Mixed) copy
    _upload_file(
        client,
        objects,
        "039. Asake - Active.mp3",
        b"clean-active-bytes-2",
        title="Active",
        artist="ASAKE",
    )
    with transaction(engine, A) as conn:
        rows = conn.execute(
            sa.select(local_songs.c.id, local_songs.c.title, local_songs.c.duplicate_of)
            .where(local_songs.c.workspace_id == A)
            .order_by(local_songs.c.id)
        ).all()
    assert len(rows) == 2
    mixed_row, clean_row = rows[0], rows[1]
    assert clean_row.duplicate_of is None
    assert mixed_row.duplicate_of == clean_row.id


def test_in_batch_dedupe_prefers_clean_then_lossless_then_larger(upload_world):
    client, _engine, _objects = upload_world
    plan = client.post(
        "/api/uploads/plan",
        headers=HEADERS,
        json={
            "files": [
                # Index 0: Mixed FLAC (loses to Clean MP3!)
                {
                    "name": "1 12 HOLY GHOST (Mixed).flac",
                    "size": 5000,
                    "sha256": _sha("holy-mixed"),
                    "title": "HOLY GHOST (Mixed)",
                    "artist": "Omah Lay",
                },
                # Index 1: Clean MP3 (smaller than Clean FLAC -> loses to Index 2)
                {
                    "name": "002. Omah Lay - Holy Ghost.mp3",
                    "size": 2000,
                    "sha256": _sha("holy-mp3"),
                },
                # Index 2: Clean FLAC (winner!)
                {
                    "name": "Omah Lay - Holy Ghost.flac",
                    "size": 4000,
                    "sha256": _sha("holy-flac"),
                },
                # Index 3: Distinct Remix (not grouped)
                {
                    "name": "Omah Lay - Holy Ghost (Remix).mp3",
                    "size": 2000,
                    "sha256": _sha("holy-remix"),
                },
            ]
        },
    )
    assert plan.status_code == 201
    uploads = plan.json()["uploads"]
    winner_id = uploads[2]["session"]["id"]
    assert uploads[2]["same_as"] is None
    assert uploads[0]["same_as"] == winner_id and uploads[0]["same_song"] is True
    assert uploads[1]["same_as"] == winner_id and uploads[1]["same_song"] is True
    assert uploads[3]["same_as"] is None


def test_preview_respects_version_groups_clean_upgrades_and_in_batch_dedupe(upload_world):
    client, engine, objects = upload_world
    # Register a mixed track in Cloud + an unlinked clean local song in the same version group
    _upload_file(
        client,
        objects,
        "1 14 Paparazzi (Mixed).flac",
        b"paparazzi-mixed-bytes",
        title="Paparazzi (Mixed)",
        artist="FOLA & Shoday",
    )
    clean_sha = _sha("paparazzi-clean-local")
    with transaction(engine, A) as conn:
        answers = store.register_songs(
            conn,
            A,
            [
                {
                    "content_sha256": clean_sha,
                    "title": "PAPARAZZI",
                    "artist": "SHODAY & FOLA",
                    "duration_s": 195.0,
                }
            ],
        )
        clean_song_id = answers[0]["song_id"]

    # Previewing clean_song_id should say `ok` (since only Mixed copy is in Cloud),
    # and two copies of the same clean song in one preview batch should dedupe in totals.
    resp = client.post(
        "/api/uploads/preview",
        headers=HEADERS,
        json={
            "files": [
                {
                    "name": "029 Shoday & FOLA Paparazzi.flac",
                    "size": 3000,
                    "sha256": clean_sha,
                    "song_id": clean_song_id,
                    "title": "PAPARAZZI",
                    "artist": "SHODAY & FOLA",
                },
                {
                    "name": "Shoday - Paparazzi.mp3",
                    "size": 1000,
                    "sha256": _sha("paparazzi-clean-mp3"),
                },
            ]
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["files"][0]["status"] == "ok"
    assert body["files"][1]["status"] == "in_cloud_library"
    assert body["totals"]["ok"] == 1
    assert body["totals"]["in_cloud_library"] == 1
    assert body["totals"]["bytes_needed"] == 3000


def test_workspace_isolation_prevents_cross_tenant_song_duplicate_flags(cloud_engine):
    flags.use("-storage.upload_check_worker +storage.upload_identity")
    try:
        for ws in (A, B):
            with transaction(cloud_engine, ws) as conn:
                quota.set_limit(conn, ws, plan_for("free"))
                personal_rights.record(conn, ws, "user-test", now=db_now(conn))
        objects = FakeS3()

        def make_client(ws_id: str) -> TestClient:
            def claims():
                return Claims(
                    "user-test", 1_000, 10_000, email="a@example.test", email_verified=True
                )

            def principal_for(_engine, _request, _claims):
                class _P:
                    workspace = type("_W", (), {"id": ws_id})()
                    user = type("_U", (), {"id": "user-test"})()

                return _P()

            app = FastAPI()
            install_routes(
                app,
                engine=cloud_engine,
                current_claims=claims,
                principal_for=principal_for,
                object_client_factory=lambda: objects,
                probe=_probe,
            )
            return TestClient(app)

        client_a = make_client(A)
        client_b = make_client(B)
        _upload_file(client_a, objects, "Burna Boy - Higher.mp3", b"ws-a-higher")

        plan_b = client_b.post(
            "/api/uploads/plan",
            headers=HEADERS,
            json={
                "files": [
                    {
                        "name": "Burna Boy - Higher.flac",
                        "size": 2048,
                        "sha256": _sha("ws-b-higher"),
                    }
                ]
            },
        )
        assert plan_b.status_code == 201
        assert plan_b.json()["uploads"][0]["duplicate_of"] is None
    finally:
        flags.use(None)
