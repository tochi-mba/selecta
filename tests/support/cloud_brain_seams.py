"""Helpers that test_cloud_brain_seams.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from selecta.cloud_brain.seams_routes import device_seam_key
from support.cloud_brain_routes import (
    _auth,
    fixture_cloud,  # noqa: F401
)

FINGERPRINT = "c" * 64


def _device(client, token: str) -> str:
    made = client.post("/api/devices", headers=_auth(token), json={"name": "Laptop"})
    assert made.status_code == 201, made.text
    return made.json()["device"]["id"]


def _report(a: int, b: int, device: str, **changes) -> dict:
    body = {
        "device_id": device,
        "a": a,
        "b": b,
        "fingerprint": FINGERPRINT,
        "option": 0,
        "move": "bass_swap_blend",
        "bars": 8,
        "exit_bar": 64,
        "entry_bar": 8,
        "a_source_start": 100.0,
        "b_source_end": 12.0,
        "passed": True,
        "near_miss": False,
        "fell_back": False,
        "audit": {"passed": True, "failures": []},
        "tried": 1,
        "implementation": "web-render-1+wsola-stretch-v1",
        "clip_sha256": "d" * 64,
        "clip_seconds": 24.0,
    }
    return {**body, **changes}


def _put(client, token, body, key=None):
    key = key or device_seam_key(body["a"], body["b"], body["fingerprint"], body["option"])
    return key, client.put(f"/api/seams/{key}", headers=_auth(token), json=body)
