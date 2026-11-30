"""Storage routes share one HTTP client for R2.

Each request makes its own `R2Client`, and each used to make its own `httpx.Client`: a new TLS
context (the certificate bundle read again, 378 ms on Windows on 2026-11-30) and a new handshake
with R2, on every upload plan, part signing, completion, playback URL and proxied read.
"""

from __future__ import annotations

from selecta.storage import api as storage_api


def _configured(monkeypatch, key: str = "key-one") -> None:
    monkeypatch.setenv("SELECTA_R2_ACCOUNT_ID", "a" * 32)
    monkeypatch.setenv("SELECTA_R2_ACCESS_KEY_ID", key)
    monkeypatch.setenv("SELECTA_R2_SECRET_ACCESS_KEY", "secret")


def test_every_r2_client_uses_the_same_http_client_and_closing_one_leaves_it_open(monkeypatch):
    _configured(monkeypatch)
    first = storage_api.r2_client()
    second = storage_api.r2_client()

    assert first is not second
    assert first._http is second._http
    first.close()
    assert not second._http.is_closed


def test_new_keys_in_the_environment_are_used_by_the_next_client(monkeypatch):
    _configured(monkeypatch, "key-one")
    one = storage_api.r2_client().presign_get("sel-originals", "a/b", 60)
    _configured(monkeypatch, "key-two")
    two = storage_api.r2_client().presign_get("sel-originals", "a/b", 60)

    assert "key-one" in one and "key-two" in two


def test_a_closed_shared_client_is_replaced(monkeypatch):
    _configured(monkeypatch)
    storage_api._shared_http().close()

    assert not storage_api.r2_client()._http.is_closed
