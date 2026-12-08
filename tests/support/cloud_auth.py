"""Helpers that test_cloud_auth.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import datetime as dt
import json
import time
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from cloud_helpers import cloud_settings
from fastapi.testclient import TestClient

from selecta.api_cloud import create_cloud_app
from selecta.identity.tokens import BadSignature, Claims, TokenExpired
from selecta.identity.workos import (
    WorkOSClient,
)

API_KEY = "sk_test_never_in_a_log_8f3a"


SECRET = "whsec_workos_test"


STAFF_ORG = "org_selecta_staff"


USER = "user_01LISTENER"


API = "https://api.workos.test"


def iso(epoch: float) -> str:
    return dt.datetime.fromtimestamp(epoch, dt.UTC).isoformat().replace("+00:00", "Z")


class FakeWorkOS:
    """WorkOS User Management in memory, served through `httpx.MockTransport`."""

    def __init__(self) -> None:
        self.users: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []
        self.fail: dict[tuple[str, str], int] = {}
        self.page_size = 2

    def add_user(self, user_id=USER, email="listener@example.test", verified=True):
        self.users[user_id] = {
            "object": "user",
            "id": user_id,
            "email": email,
            "email_verified": verified,
            "created_at": iso(time.time() - 3600),
        }

    def add_session(self, sid, user_id=USER, created_at=None, status="active"):
        self.sessions[sid] = {
            "object": "session",
            "id": sid,
            "user_id": user_id,
            "status": status,
            "created_at": iso(created_at or time.time() - 600),
        }

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {API_KEY}"
        method, path = request.method, request.url.path
        self.calls.append((method, path))
        for (fail_method, prefix), status in self.fail.items():
            if method == fail_method and path.startswith(prefix):
                return httpx.Response(status, json={"message": "nope"})
        parts = path.strip("/").split("/")
        if method == "GET" and len(parts) == 4 and parts[3] == "sessions":
            mine = [s for s in self.sessions.values() if s["user_id"] == parts[2]]
            start = int(request.url.params.get("after") or 0)
            page = mine[start : start + self.page_size]
            after = str(start + self.page_size) if start + self.page_size < len(mine) else None
            return httpx.Response(200, json={"data": page, "list_metadata": {"after": after}})
        if method == "GET" and len(parts) == 3:
            found = self.users.get(parts[2])
            return httpx.Response(200, json=found) if found else httpx.Response(404, json={})
        if method == "DELETE" and len(parts) == 3:
            return httpx.Response(202) if self.users.pop(parts[2], None) else httpx.Response(404)
        if method == "POST" and path == "/user_management/sessions/revoke":
            session = self.sessions.get(json.loads(request.content)["session_id"])
            if session is None:
                return httpx.Response(404, json={})
            session["status"] = "revoked"
            return httpx.Response(200, json=session)
        return httpx.Response(400, json={})

    def client(self) -> WorkOSClient:
        return WorkOSClient(API_KEY, api_base=API, transport=httpx.MockTransport(self.handle))

    def count(self, method: str, prefix: str) -> int:
        return sum(1 for m, p in self.calls if m == method and p.startswith(prefix))


class Tokens:
    """A verifier whose tokens the test mints: each token string maps to its claims."""

    def __init__(self) -> None:
        self.claims: dict[str, Claims] = {}

    def issue(self, token, subject=USER, *, sid=None, iat=None, email=None, org=None):
        now = time.time()
        self.claims[token] = Claims(
            subject,
            now if iat is None else iat,
            now + 600,
            email=email,
            email_verified=email is not None,
            session_id=sid,
            organization_id=org,
        )
        return {"Authorization": f"Bearer {token}"}

    def verify(self, token: str) -> Claims:
        if token == "expired":
            raise TokenExpired("expired")
        if token not in self.claims:
            raise BadSignature("not a token this test minted")
        return self.claims[token]


@pytest.fixture(name="world")
def fixture_world(cloud_engine):
    fake, tokens = FakeWorkOS(), Tokens()
    workos = fake.client()
    settings = replace(
        cloud_settings(),
        workos_webhook_secret=SECRET,
        staff_organization_id=STAFF_ORG,
        require_workos=True,
    )
    app = create_cloud_app(settings, engine=cloud_engine, verifier=tokens, workos=workos)
    with TestClient(app) as http:
        yield SimpleNamespace(http=http, fake=fake, tokens=tokens, engine=cloud_engine)
    workos.close()


def onboard(w, token="first", subject=USER, **claims) -> dict:
    if subject not in w.fake.users:
        w.fake.add_user(subject, f"{subject}@example.test")
    headers = w.tokens.issue(token, subject, **claims)
    answer = w.http.post("/api/onboarding/complete", headers=headers, json={"age_confirmed": True})
    assert answer.status_code == 201, answer.text
    return answer.json()
