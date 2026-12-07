"""Helpers that test_business_kiosk.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import base64

import pytest
import sqlalchemy as sa
from cloud_party import ALICE, auth
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from selecta import flags
from selecta.billing import stripe_sync
from selecta.business import kiosk, orgs, venues, zones
from selecta.identity.schema import users
from selecta.persistence import db_now, transaction


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Player:
    """One kiosk: its own browser and its own device key."""

    def __init__(self, party, machine: str = "machine-one-1234") -> None:
        self.client = party.guest_client()
        self.key = ec.generate_private_key(ec.SECP256R1())
        public = self.key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        self.public_key = b64(public)
        self.machine = machine
        self.nonce: str | None = None
        self.device_id: str | None = None

    def sign(self, nonce: str) -> str:
        der = self.key.sign(f"{kiosk.SIGNED_PREFIX}{nonce}".encode(), ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der)
        return b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))

    def start(self):
        return self.client.post(
            "/api/kiosk/pairings",
            json={"public_key": self.public_key, "machine_id": self.machine},
        )

    def collect(self):
        answer = self.client.get("/api/kiosk/pairings/status")
        body = answer.json()
        self.nonce = body.get("nonce", self.nonce)
        self.device_id = body.get("device_id", self.device_id)
        return body

    def heartbeat(self, nonce: str | None = None, version: str = "2026.11.1"):
        used = nonce if nonce is not None else (self.nonce or "restart")
        answer = self.client.post(
            "/api/kiosk/heartbeat",
            json={
                "nonce": used,
                "signature": self.sign(used),
                "kiosk_version": version,
                "song_index": 0,
                "offset_ms": 0,
                "state": "playing",
            },
        )
        if answer.status_code == 200:
            self.nonce = answer.json()["nonce"]
        return answer


@pytest.fixture(name="on")
def fixture_on():
    flags.use("+business.orgs +business.kiosk +business.offline +business.zones")
    yield
    flags.use(None)


@pytest.fixture(name="venue")
def fixture_venue(party, on):
    with transaction(party.engine) as conn:
        now = int(db_now(conn))
        alice = conn.execute(
            sa.select(users.c.id).where(users.c.auth_subject == "user_alice")
        ).scalar_one()
        org = orgs.create(conn, owner_user_id=alice, name="Alice bars", now=now)
        stripe_sync.grant_override(
            conn,
            workspace_id=org["id"],
            plan_id="premium",
            reason="test org",
            actor="tests",
            expires_at=db_now(conn) + 86_400,
        )
    with transaction(party.engine, org["id"]) as conn:
        now = int(db_now(conn))
        place = venues.create(
            conn, org["id"], name="High Street", timezone="Europe/London", country="GB", now=now
        )
        bar = zones.create(conn, org["id"], place["id"], name="Bar", now=now)
    return {"org": org["id"], "venue": place["id"], "zone": bar["id"]}


def pair(party, venue, player: Player, **extra):
    started = player.start()
    assert started.status_code == 201, started.text
    code = started.json()["pairing_code"]
    return party.client.post(
        "/api/kiosk/pair",
        headers=auth(ALICE, venue["org"]),
        json={"code": code, "zone_id": venue["zone"], **extra},
    )
