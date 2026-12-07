"""Upload checks on a worker (`storage.upload_check_worker`, `storage.upload_checks`).

With the flag on, completing an upload hands its check to one `upload.check` job and answers
`checking`; the API never downloads or decodes the file. The worker's handler runs the API's own
sandboxed check on the staged file the gateway signed for that job alone, and the gateway's
applier keeps or refuses the file exactly as the API's own check does, once however often it is
told. A check that ends without a result is refused, so nothing is kept unchecked and nothing
waits for ever. With the flag off the API checks the file itself, as before
(`tests/test_cloud_upload_api.py`).
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from support.cloud_upload_api import HEADERS, ClosingS3, _cloud_app, _plan, _send, _wav
from upload_hostile_files import HOSTILE

from selecta import flags
from selecta.admin.state import DbWorkControls
from selecta.business.weight import business_policy
from selecta.persistence import transaction
from selecta.scheduling.policy import WorkerCaps
from selecta.storage import api as storage_api
from selecta.storage import upload_checks
from selecta.storage.audio_check import MESSAGES, NOT_AUDIO
from selecta.storage.schema import assets, upload_sessions
from selecta.usage import quota
from selecta.work.cloud_ports import CloudJobEntitlements
from selecta.work.errors import ResultRejected
from selecta.work.schema import jobs, outbox_events
from selecta.work.store import JobStore
from selecta.workers.context import InputInvalid
from selecta.workers.upload_check import check_upload

WORKSPACE = "workspace-a"


def _never(_path, _known=None):
    raise AssertionError("the API must not check the file itself")


def _completed(client, objects, data: bytes, name: str = "a.mp3") -> str:
    (planned,) = _plan(client, {"name": name, "size": len(data)})
    _send(objects, data)
    return planned["session"]["id"]


def _job(engine, session_id: str):
    with engine.connect() as conn:
        row = conn.execute(sa.select(jobs).where(
            jobs.c.idempotency_key == upload_checks.idempotency_key(session_id))).mappings().one()
    return SimpleNamespace(**row)


def _apply(engine, objects, job, result, store=None) -> None:
    apply = upload_checks.applier(engine, store,
                                  lambda: (storage_api.uploads_for(objects), objects))
    with transaction(engine, job.workspace_id) as conn:
        apply(conn, job, result, None)


def _probe(data: bytes) -> dict:
    return {"format": "mp3", "duration_s": 90.0, "sample_rate": 44_100, "channels": 2,
            "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
            "explicit_tag": "nonsense", "isrc_tag": None, "tags": {"title": "A\x00 song"}}


def _session(engine, session_id: str):
    with engine.connect() as conn:
        return conn.execute(sa.select(upload_sessions).where(
            upload_sessions.c.id == session_id)).mappings().one()


def test_completing_hands_the_check_to_one_worker_job_and_says_checking(cloud_engine):
    objects = ClosingS3()
    with _cloud_app(cloud_engine, objects, probe=_never) as client:
        session_id = _completed(client, objects, b"x" * 10)
        first = client.post(f"/api/uploads/{session_id}/complete", headers=HEADERS).json()
        again = client.post(f"/api/uploads/{session_id}/complete", headers=HEADERS).json()
    assert first["status"] == again["status"] == "checking"
    assert objects.count("get_object") == 0  # nothing downloaded or decoded on the API
    with cloud_engine.connect() as conn:
        made = conn.execute(sa.select(jobs).where(jobs.c.type == "upload.check")).mappings().all()
    assert len(made) == 1
    (job,) = made
    assert (job["pool"], job["lane"], job["flag_id"]) == (
        "cpu-light", "interactive", "storage.upload_check_worker")
    assert job["input_ref"]["session_id"] == session_id
    assert job["input_ref"]["staged"] == _session(cloud_engine, session_id)["staging_key"]
    assert job["input_ref"]["size"] == 10
    assert "storage.upload_identity" in job["input_ref"]["flags"]


def test_a_workers_answer_keeps_the_file_once_however_often_it_comes(cloud_engine):
    objects = ClosingS3()
    data = b"x" * 10
    with _cloud_app(cloud_engine, objects, probe=_never) as client:
        session_id = _completed(client, objects, data)
        client.post(f"/api/uploads/{session_id}/complete", headers=HEADERS)
        job = _job(cloud_engine, session_id)
        result = {"ok": True, "probe": _probe(data), "audio_id": None}
        store = JobStore(cloud_engine, business_policy(),
                         entitlements=CloudJobEntitlements(cloud_engine), controls=DbWorkControls())
        _apply(cloud_engine, objects, job, result, store)
        _apply(cloud_engine, objects, job, result, store)  # a repeat changes nothing
        read = client.post("/api/uploads/checks", headers=HEADERS, json={"ids": [session_id]})
    assert read.status_code == 200, read.text
    (answer,) = read.json()["uploads"]
    assert answer["status"] == "accepted" and answer["asset_id"] == session_id
    with cloud_engine.connect() as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(assets)).scalar_one() == 1
        assert quota.usage(conn, WORKSPACE).committed_bytes == len(data)
        events = conn.execute(sa.select(outbox_events.c.payload).where(
            outbox_events.c.topic == upload_checks.TOPIC)).scalars().all()
    assert [event["status"] for event in events] == ["accepted"]
    with cloud_engine.connect() as conn:
        analysed = conn.execute(sa.select(jobs.c.type).where(jobs.c.type == "analyse.song")).all()
    assert len(analysed) == 1  # its analysis is queued once it is kept, as the API's check does
    assert ("delete_object", "sel-staging") in {call[:2] for call in objects.calls}


def test_a_workers_refusal_refuses_with_the_sandboxs_code_and_the_servers_words(cloud_engine):
    objects = ClosingS3()
    with _cloud_app(cloud_engine, objects, probe=_never) as client:
        session_id = _completed(client, objects, b"x" * 10)
        client.post(f"/api/uploads/{session_id}/complete", headers=HEADERS)
        _apply(cloud_engine, objects, _job(cloud_engine, session_id),
               {"ok": False, "code": NOT_AUDIO, "message": "worker words are never shown"})
        (answer,) = client.post("/api/uploads/checks", headers=HEADERS,
                                json={"ids": [session_id]}).json()["uploads"]
    assert answer["status"] == "rejected"
    assert answer["rejection_code"] == NOT_AUDIO and answer["error"] == MESSAGES[NOT_AUDIO]
    assert _session(cloud_engine, session_id)["refusal_code"] == NOT_AUDIO
    with cloud_engine.connect() as conn:
        assert quota.usage(conn, WORKSPACE).reserved_bytes == 0


def test_an_answer_that_is_not_one_is_refused_and_keeps_nothing(cloud_engine):
    objects = ClosingS3()
    with _cloud_app(cloud_engine, objects, probe=_never) as client:
        session_id = _completed(client, objects, b"x" * 10)
        client.post(f"/api/uploads/{session_id}/complete", headers=HEADERS)
        job = _job(cloud_engine, session_id)
        for garbled in (None, {"ok": True}, {"ok": True, "probe": {"format": "../x"}}):
            with pytest.raises(ResultRejected):
                _apply(cloud_engine, objects, job, garbled)
    assert _session(cloud_engine, session_id)["status"] == "checking"
    assert upload_checks.verdict_from({"ok": False, "code": "made_up"}).code == "unreadable_audio"


def test_a_check_that_ended_without_a_result_is_refused_when_next_asked(cloud_engine):
    objects = ClosingS3()
    with _cloud_app(cloud_engine, objects, probe=_never) as client:
        session_id = _completed(client, objects, b"x" * 10)
        client.post(f"/api/uploads/{session_id}/complete", headers=HEADERS)
        job = _job(cloud_engine, session_id)
        JobStore(cloud_engine).cancel(job.workspace_id, job.id)
        (answer,) = client.post("/api/uploads/checks", headers=HEADERS,
                                json={"ids": [session_id]}).json()["uploads"]
        again = client.post(f"/api/uploads/{session_id}/complete", headers=HEADERS).json()
    assert answer["status"] == "rejected" and answer["rejection_code"] == upload_checks.CHECK_FAILED
    assert again["status"] == "rejected"
    with cloud_engine.connect() as conn:
        assert quota.usage(conn, WORKSPACE).reserved_bytes == 0


def test_a_result_no_applier_saw_is_applied_by_whoever_looks_next(cloud_engine):
    objects = ClosingS3()
    data = b"x" * 10
    with _cloud_app(cloud_engine, objects, probe=_never) as client:
        session_id = _completed(client, objects, data)
        client.post(f"/api/uploads/{session_id}/complete", headers=HEADERS)
        # a store with no applier (say, a gateway deployed before this one) marks it succeeded
        store = JobStore(cloud_engine)
        claimed = store.claim("cpu-light", WorkerCaps(pool="cpu-light"))
        store.start(claimed.attempt_id, claimed.fencing_token)
        store.complete(claimed.attempt_id, claimed.fencing_token,
                       result={"ok": True, "probe": _probe(data)})
        swept = upload_checks.sweep_unfinished(cloud_engine, storage_api.uploads_for(objects))
    assert swept == 1
    assert _session(cloud_engine, session_id)["status"] == "accepted"


def test_with_the_flag_off_the_api_checks_the_file_itself(cloud_engine):
    flags.use("-storage.upload_check_worker")
    objects = ClosingS3()
    with _cloud_app(cloud_engine, objects) as client:
        session_id = _completed(client, objects, b"x" * 10)
        body = client.post(f"/api/uploads/{session_id}/complete", headers=HEADERS).json()
        read = client.post("/api/uploads/checks", headers=HEADERS, json={"ids": [session_id]})
    assert body["status"] == "accepted"
    assert read.status_code == 404
    with cloud_engine.connect() as conn:
        made = conn.execute(sa.select(jobs.c.type)).scalars().all()
    assert "upload.check" not in made


# --- the worker's handler and the gateway's signing ----------------------------------------------


class _Context:
    def __init__(self, scratch: Path, source: Path):
        self.scratch = scratch
        self.source = source

    def download_input(self, selector, destination):
        assert selector == 0
        shutil.copyfile(self.source, destination)
        return destination

    def check_in(self):
        pass

    def progress(self, *_args):
        pass


def _handler_job(path: Path, **ref):
    return SimpleNamespace(workspace_id=WORKSPACE, input_ref={
        "session_id": "s1", "staged": "s/s1/object", "size": path.stat().st_size,
        "audio_id": False, **ref})


def test_the_worker_runs_the_same_sandboxed_check(tmp_path):
    tone = _wav(tmp_path / "tone.wav")
    (tmp_path / "a").mkdir()
    kept = check_upload(_handler_job(tone), _Context(tmp_path / "a", tone))
    assert kept["ok"] is True
    found = upload_checks.verdict_from(kept)
    assert (found.probe.format, found.probe.sample_rate, found.probe.channels) == ("wav", 44_100, 2)
    assert found.probe.sha256 == hashlib.sha256(tone.read_bytes()).hexdigest()

    page = tmp_path / "song.mp3"
    page.write_bytes(b"<html>not audio, whatever the name says</html>")
    (tmp_path / "b").mkdir()
    refused = check_upload(_handler_job(page), _Context(tmp_path / "b", page))
    assert refused == {"ok": False, "code": NOT_AUDIO}


def test_the_worker_refuses_a_job_that_names_no_upload(tmp_path):
    tone = _wav(tmp_path / "tone.wav")
    with pytest.raises(InputInvalid):
        check_upload(_handler_job(tone, session_id="../x"), _Context(tmp_path, tone))


def test_the_gateway_signs_only_the_jobs_own_upload_while_it_is_checked(cloud_engine, monkeypatch):
    from selecta.work import cloud_ports

    objects = ClosingS3()
    monkeypatch.setattr(storage_api, "_r2_client", lambda: objects)
    objects.presign_get = lambda bucket, key, ttl: f"https://objects.test/{bucket}/{key}"
    with _cloud_app(cloud_engine, objects, probe=_never) as client:
        session_id = _completed(client, objects, b"x" * 10)
        client.post(f"/api/uploads/{session_id}/complete", headers=HEADERS)
    job = _job(cloud_engine, session_id)
    (signed,) = cloud_ports.signed_inputs(job, cloud_engine)
    assert signed["key"] == f"s/{session_id}/object" and signed["size_bytes"] == 10
    other = SimpleNamespace(**{**job.__dict__, "workspace_id": "workspace-b"})
    with pytest.raises(ValueError):
        cloud_ports.signed_inputs(other, cloud_engine)
    elsewhere = SimpleNamespace(**{**job.__dict__, "input_ref": {
        **job.input_ref, "staged": "s/someone-else/object"}})
    with pytest.raises(ValueError):
        cloud_ports.signed_inputs(elsewhere, cloud_engine)
    with pytest.raises(ValueError):
        cloud_ports.signed_inputs(job)  # no database, no signature


def test_the_gateway_applies_upload_checks(cloud_engine):
    from selecta.gateway_cloud import register_upload_checks

    store = JobStore(cloud_engine)
    register_upload_checks(cloud_engine, store)
    assert "upload.check" in store.appliers


def test_a_cpu_light_worker_runs_upload_checks():
    from selecta.workers import cloud

    assert "upload.check" in cloud.handlers_for("cpu-light", "ffmpeg")
    assert "upload.check" not in cloud.handlers_for("cpu-heavy", "ffmpeg")


@pytest.mark.parametrize("name", list(HOSTILE))
def test_every_hostile_file_is_refused_by_the_worker_with_the_apis_code(tmp_path, name):
    build, code = HOSTILE[name]
    source = build(tmp_path / "upload.bin")
    if not source.stat().st_size:
        pytest.skip("an empty file is refused at planning, before any upload exists")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    answer = check_upload(_handler_job(source), _Context(scratch, source))
    assert answer == {"ok": False, "code": code}
    # the server reads it back as the same refusal, in its own words
    verdict = upload_checks.verdict_from(answer)
    assert (verdict.code, verdict.reason) == (code, MESSAGES[code])
