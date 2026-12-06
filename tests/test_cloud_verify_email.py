"""Sending the verification email again (T-20261125-5557, flag `cloud.verify_email_resend`).

The verify-email gate's Resend email asks `POST /api/account/verification-email`, which asks
WorkOS to send the message again. One a minute and five an hour per person, kept in the database
(`identity/verify_email.py`); the answer says the real seconds until the next, for the gate's ring.
WorkOS is a fake behind `httpx.MockTransport`, driven through the real `WorkOSClient`.
"""

from __future__ import annotations

import time

import httpx
import pytest
import sqlalchemy as sa
from cloud_helpers import cloud_settings
from fastapi.testclient import TestClient

from selecta import flags
from selecta.api_cloud import create_cloud_app
from selecta.identity.tokens import BadSignature, Claims
from selecta.identity.workos import WorkOSClient
from selecta.persistence import transaction
from selecta.usage.schema import rate_buckets

API_KEY = "sk_test_verify_email_only"
API = "https://api.workos.test"
USER = "user_01UNVERIFIED"
SEND = f"/user_management/users/{USER}/email_verification/send"


class Tokens:
    def __init__(self) -> None:
        self.claims: dict[str, Claims] = {}

    def issue(self, token: str, subject: str = USER) -> dict[str, str]:
        now = time.time()
        self.claims[token] = Claims(subject, now, now + 600, email=None, email_verified=False)
        return {"Authorization": f"Bearer {token}"}

    def verify(self, token: str) -> Claims:
        if token not in self.claims:
            raise BadSignature("not a token this test minted")
        return self.claims[token]


@pytest.fixture
def world(cloud_engine):
    sent: list[str] = []
    failing = {"status": 0}

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {API_KEY}"
        if failing["status"]:
            return httpx.Response(failing["status"], json={"message": "nope"})
        if request.method == "POST" and request.url.path.endswith("/email_verification/send"):
            sent.append(request.url.path)
            return httpx.Response(200, json={"object": "user", "id": USER})
        return httpx.Response(400, json={})

    # the API's own per-process limits are ratelimit.py's tests; these are the email's own
    flags.use("-cloud.rate_limits")
    tokens = Tokens()
    workos = WorkOSClient(API_KEY, api_base=API, transport=httpx.MockTransport(handle))
    app = create_cloud_app(cloud_settings(), engine=cloud_engine, verifier=tokens, workos=workos)
    with TestClient(app) as http:
        yield http, tokens, sent, failing, cloud_engine
    workos.close()


def rewind(engine, seconds: float) -> None:
    """Move every verification bucket's last top-up back, as if `seconds` had passed."""
    with transaction(engine) as conn:
        conn.execute(
            rate_buckets.update().where(rate_buckets.c.name.like("verify_%"))
            .values(updated_at=rate_buckets.c.updated_at - seconds)
        )


def test_an_unverified_person_can_send_it_again_once_a_minute_and_hears_the_real_wait(world):
    http, tokens, sent, _failing, _engine = world
    headers = tokens.issue("unverified")
    first = http.post("/api/account/verification-email", headers=headers)
    assert first.status_code == 200, first.text
    assert first.json() == {"sent": True, "retry_after_s": 60}
    assert sent == [SEND]
    again = http.post("/api/account/verification-email", headers=headers)
    assert again.status_code == 429
    detail = again.json()["detail"]
    assert detail["code"] == "verification_email_wait"
    assert 55 <= detail["retry_after_s"] <= 60
    assert again.headers["Retry-After"] == str(detail["retry_after_s"])
    assert "sent a moment ago" in detail["message"]
    assert sent == [SEND]


def test_five_an_hour_and_the_wait_after_the_fifth_is_the_real_one(world):
    http, tokens, sent, _failing, engine = world
    headers = tokens.issue("unverified")
    for _ in range(5):
        answer = http.post("/api/account/verification-email", headers=headers)
        assert answer.status_code == 200, answer.text
        rewind(engine, 61)
    sixth = http.post("/api/account/verification-email", headers=headers)
    assert sixth.status_code == 429
    # five sends 61 s apart left about 0.42 of a send in the hour's bucket: about 7 minutes more
    assert 380 <= sixth.json()["detail"]["retry_after_s"] <= 450
    assert len(sent) == 5


def test_a_send_that_fails_gives_the_minute_back(world):
    http, tokens, sent, failing, _engine = world
    headers = tokens.issue("unverified")
    failing["status"] = 500
    broken = http.post("/api/account/verification-email", headers=headers)
    assert broken.status_code == 503
    assert broken.json()["detail"]["code"] == "identity_unavailable"
    failing["status"] = 0
    fine = http.post("/api/account/verification-email", headers=headers)
    assert fine.status_code == 200, fine.text
    assert sent == [SEND]


def test_the_buckets_never_name_the_person_and_are_forgotten_after_an_hour(world):
    http, tokens, _sent, _failing, engine = world
    first = http.post("/api/account/verification-email", headers=tokens.issue("a"))
    assert first.status_code == 200
    with engine.connect() as conn:
        names = conn.execute(sa.select(rate_buckets.c.name)).scalars().all()
    assert len(names) == 2 and not any(USER in name for name in names)
    rewind(engine, 3601)
    other = tokens.issue("b", subject="user_01SOMEONEELSE")
    assert http.post("/api/account/verification-email", headers=other).status_code == 200
    with engine.connect() as conn:
        left = conn.execute(sa.select(rate_buckets.c.name)).scalars().all()
    assert len(left) == 2 and not set(left) & set(names)


def test_signed_in_is_needed_and_the_flag_turns_the_route_off(world):
    http, tokens, sent, _failing, _engine = world
    assert http.post("/api/account/verification-email").status_code == 401
    owner = flags.route_owners()["POST /api/account/verification-email"]
    assert owner == "cloud.verify_email_resend"
    flags.use("-cloud.rate_limits,-cloud.verify_email_resend")
    off = http.post("/api/account/verification-email", headers=tokens.issue("unverified"))
    assert (off.status_code, off.json()["code"]) == (403, "flag_off")
    assert sent == []
