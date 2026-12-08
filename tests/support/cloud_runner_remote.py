"""Helpers that test_cloud_runner_remote.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from selecta.scheduling.policy import WorkerCaps
from selecta.work.gateway_api import install_routes
from selecta.workers.remote import RemoteWorkerClient
from support.cloud_jobs import Outputs, make_store

TOKEN_SECRET = "remote-worker-token-secret-long-enough-for-hs256"


BOOTSTRAP = "remote-worker-bootstrap-secret-long-enough-too"


STORAGE = "https://bucket.account.r2.cloudflarestorage.com"


HASH = "c" * 64


def bridge(app: FastAPI) -> httpx.MockTransport:
    client = TestClient(app)

    def forward(request: httpx.Request) -> httpx.Response:
        answer = client.request(
            request.method, request.url.path, content=request.content,
            headers={k: v for k, v in request.headers.items() if k.lower() != "host"},
        )
        return httpx.Response(answer.status_code, headers=answer.headers,
                              content=answer.content, request=request)

    return httpx.MockTransport(forward)


def output_key(job, attempt_id: str, name: str) -> str:
    return f"w/{job.workspace_id}/analysis/{HASH}/attempts/{attempt_id}/{name}"


@pytest.fixture(name="gateway")
def fixture_gateway(cloud_engine):
    outputs = Outputs()
    store = make_store(cloud_engine, verifier=outputs)
    app = FastAPI()
    install_routes(
        app, store=store, token_secret=TOKEN_SECRET, bootstrap_token=BOOTSTRAP,
        allowed_pools=frozenset({"cpu-heavy", "cpu-light"}),
        sign_inputs=lambda job: [{"name": "song.flac", "key": "w/x/song.flac",
                                  "url": f"{STORAGE}/song.flac?sig=1"}],
        output_prefix_for=lambda job, attempt_id: f"prefix/{attempt_id}/",
        sign_outputs=lambda attempt, names: [
            {"key": output_key(store.job(attempt.job_id), attempt.id, name),
             "url": f"{STORAGE}/{name}?sig=2", "headers": {"x-amz-acl": "private",
                                                           "Authorization": "no"}}
            for name in names
        ],
    )
    return SimpleNamespace(store=store, app=app, transport=bridge(app), outputs=outputs)


def enroll(gateway, pool: str = "cpu-heavy", clock=None, **values) -> RemoteWorkerClient:
    caps = WorkerCaps(pool=pool, slots=2, job_types=values.pop("job_types", None))
    options = {"clock": clock} if clock is not None else {}
    return RemoteWorkerClient.register(
        "https://gateway.test", caps, bootstrap_token=BOOTSTRAP, api_transport=gateway.transport,
        heartbeat_s=0.01, **options, **values,
    )


def answer(status: int, payload=None, content: bytes | None = None) -> httpx.Response:
    request = httpx.Request("POST", "https://gateway.test/x")
    if content is not None:
        return httpx.Response(status, content=content, request=request)
    return httpx.Response(status, json=payload, request=request)
