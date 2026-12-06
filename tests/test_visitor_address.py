"""The visitor's address is believed from Cloudflare only (T-20261124-18b2).

The rate limits, Rooms and kiosks key on one function, `visitor_address.client_ip`. The header
Cloudflare sets (`cf-connecting-ip`) counts only when the nearest public address on the request's
path is in Cloudflare's published ranges.

To refresh the ranges: copy https://www.cloudflare.com/ips-v4 and https://www.cloudflare.com/ips-v6
into `CLOUDFLARE_RANGES` and set `CLOUDFLARE_READ` to the day you read them.
"""

from __future__ import annotations

import datetime as dt
import ipaddress
from pathlib import Path

import pytest
from starlette.requests import Request

from selecta import flags, ratelimit, visitor_address
from selecta.rooms import api_common

ROOT = Path(__file__).resolve().parents[1]
HEADER = "cf-connecting-ip"
CLOUDFLARE_EDGE = "162.158.10.20"  # in 162.158.0.0/15
RENDER_PROXY = "10.204.3.7"
VISITOR = "81.2.69.142"  # public addresses: the documentation ranges are not global
FORGER = "5.6.7.8"


def request(peer: str, headers: dict[str, str] | None = None) -> Request:
    raw = [(name.lower().encode(), value.encode()) for name, value in (headers or {}).items()]
    return Request({"type": "http", "method": "GET", "path": "/api/x", "headers": raw,
                    "client": (peer, 40000), "query_string": b""})


@pytest.fixture(autouse=True)
def behind_cloudflare(monkeypatch):
    monkeypatch.setenv(visitor_address.CLIENT_IP_HEADER, HEADER)
    flags.use(None)
    yield
    flags.use(None)


def test_through_cloudflare_the_header_names_the_visitor():
    # Render's proxy is the socket peer and appended Cloudflare's edge to X-Forwarded-For
    path = {HEADER: VISITOR, "x-forwarded-for": f"{VISITOR}, {CLOUDFLARE_EDGE}"}
    seen = request(RENDER_PROXY, path)
    assert visitor_address.client_ip(seen) == VISITOR
    # a Cloudflare edge as the socket peer itself
    assert visitor_address.client_ip(request(CLOUDFLARE_EDGE, {HEADER: VISITOR})) == VISITOR


def test_a_caller_who_skips_cloudflare_cannot_name_their_own_address():
    forged = {HEADER: VISITOR, "x-forwarded-for": f"{CLOUDFLARE_EDGE}, {FORGER}"}
    assert visitor_address.client_ip(request(RENDER_PROXY, forged)) == FORGER
    assert visitor_address.client_ip(request(FORGER, {HEADER: VISITOR})) == FORGER


def test_a_request_from_inside_the_platform_or_a_test_client_is_read_as_before():
    assert visitor_address.client_ip(request(RENDER_PROXY, {HEADER: VISITOR})) == VISITOR
    assert visitor_address.client_ip(request("testclient", {HEADER: VISITOR})) == VISITOR
    assert visitor_address.client_ip(request("127.0.0.1")) == "127.0.0.1"


def test_off_the_header_is_believed_from_anyone():
    flags.use(f"-{visitor_address.FLAG}")
    assert visitor_address.client_ip(request(FORGER, {HEADER: VISITOR})) == VISITOR


def test_without_a_header_name_the_nearest_public_address_is_the_visitor(monkeypatch):
    monkeypatch.delenv(visitor_address.CLIENT_IP_HEADER)
    assert visitor_address.client_ip(request(FORGER, {HEADER: VISITOR})) == FORGER
    assert visitor_address.client_ip(request("testclient", {HEADER: VISITOR})) == "testclient"


@pytest.mark.parametrize(("value", "parsed"), [
    ("1.2.3.4", "1.2.3.4"), (" 1.2.3.4:8080 ", "1.2.3.4"), ("[2606:4700::1]:443", "2606:4700::1"),
    ("::ffff:162.158.1.1", "162.158.1.1"), ("unknown", None), ("", None),
])
def test_addresses_are_read_with_or_without_a_port(value, parsed):
    address = visitor_address.parse(value)
    assert (str(address) if address else None) == parsed


def test_cloudflares_ranges_are_well_formed_and_dated():
    ranges = visitor_address.CLOUDFLARE_RANGES
    assert {network.version for network in ranges} == {4, 6}
    assert all(network.is_global for network in ranges)
    assert visitor_address.CLOUDFLARE_SOURCE == "https://www.cloudflare.com/ips/"
    dt.date.fromisoformat(visitor_address.CLOUDFLARE_READ)
    assert visitor_address.is_cloudflare(ipaddress.ip_address("2a06:98c0::1"))
    assert not visitor_address.is_cloudflare(ipaddress.ip_address(FORGER))


def test_the_rate_limits_rooms_and_kiosks_share_one_function():
    """The copies the smell scan found (T-20261206-a6ef) are one function now."""
    assert ratelimit.client_ip is visitor_address.client_ip
    assert api_common.client_ip is visitor_address.client_ip
    assert api_common.CLIENT_IP_HEADER == visitor_address.CLIENT_IP_HEADER
    readers = sorted(
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "src" / "selecta").rglob("*.py")
        if "request.client.host" in path.read_text("utf-8")
    )
    # billing still reads the socket peer for a checkout consent's hashed address
    # (T-20261206-e413), so it is named here until it moves to client_ip
    assert readers == ["src/selecta/billing/api.py", "src/selecta/visitor_address.py"]
