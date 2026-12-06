"""The visitor's address: the one function the API's rate limits, Rooms and kiosks key on.

Behind Cloudflare the API's socket peer is Render's own proxy, and the visitor's address is in
the header Cloudflare sets, named by `SELECTA_CLIENT_IP_HEADER` (`cf-connecting-ip` in the
Blueprint). Anyone who reaches the bare onrender.com address can set that header to anything, and
so pick their own rate-limit bucket or empty someone else's (T-20261124-18b2).

With `cloud.cloudflare_visitor_address` on, the header is believed only when the request reached
the platform from Cloudflare. The **edge** is the nearest public address on the request's path:
the socket peer if it is public, else the rightmost public entry in `X-Forwarded-For`, which the
platform's own proxies append to. An edge in Cloudflare's published ranges (`CLOUDFLARE_RANGES`)
means Cloudflare set the header, so it is the visitor; any other edge is the visitor itself, and
the header is ignored. A request with no public address on its path came from inside the
platform (or a test client), and the header is believed as before; the first request of each
kind a process sees is logged, without its addresses, so a deploy shows which one it meets.

Off, or outside Cloud: the header is believed from anyone, as before.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import threading

from starlette.requests import Request

log = logging.getLogger(__name__)

FLAG = "cloud.cloudflare_visitor_address"
CLIENT_IP_HEADER = "SELECTA_CLIENT_IP_HEADER"

CLOUDFLARE_SOURCE = "https://www.cloudflare.com/ips/"
CLOUDFLARE_READ = "2026-12-06"
"""When `CLOUDFLARE_RANGES` was copied from `CLOUDFLARE_SOURCE` (its ips-v4 and ips-v6 lists).
Cloudflare announces changes there; tests/test_visitor_address.py says how to refresh it."""
CLOUDFLARE_RANGES = tuple(ipaddress.ip_network(cidr) for cidr in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22",
    "141.101.64.0/18", "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20",
    "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32",
    "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32",
))

Address = ipaddress.IPv4Address | ipaddress.IPv6Address
_seen: set[str] = set()
_seen_lock = threading.Lock()


def parse(value: str) -> Address | None:
    """An address from a header entry or a socket peer: `1.2.3.4`, `1.2.3.4:80`, `[::1]:80`."""
    text = value.strip()
    if text.startswith("[") and "]" in text:
        text = text[1:text.index("]")]
    elif text.count(":") == 1:
        text = text.split(":", 1)[0]
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def is_cloudflare(address: Address) -> bool:
    return any(address in network for network in CLOUDFLARE_RANGES
               if network.version == address.version)


def edge(request: Request) -> Address | None:
    """The nearest public address on the request's path, or None when every hop is the
    platform's own (private, loopback or not an address, such as a test client's name)."""
    peer = request.client.host if request.client else ""
    hops = [*request.headers.get("x-forwarded-for", "").split(","), peer]
    for hop in reversed(hops):
        address = parse(hop)
        if address is not None and address.is_global:
            return address
    return None


def _note(source: str) -> None:
    with _seen_lock:
        if source in _seen:
            return
        _seen.add(source)
    log.info("visitor address: the first request from %s", source)


def _checking() -> bool:
    from selecta import flags

    return flags.on_if_known(FLAG, build_only=True)


def client_ip(request: Request) -> str:
    """The visitor's address, as the rate limits, Rooms and kiosks key on it."""
    header = os.environ.get(CLIENT_IP_HEADER, "").strip().lower()
    named = request.headers.get(header, "").split(",")[0].strip() if header else ""
    peer = request.client.host if request.client else "unknown"
    if not _checking():
        return named or peer
    nearest = edge(request)
    if nearest is None:
        _note("inside the platform (no public address on its path)")
        return named or peer
    if is_cloudflare(nearest):
        _note("Cloudflare")
        visitor = parse(named) if named else None
        return str(visitor) if visitor is not None else str(nearest)
    _note("outside Cloudflare (its header ignored)")
    return str(nearest)


__all__ = [
    "CLIENT_IP_HEADER", "CLOUDFLARE_RANGES", "CLOUDFLARE_READ", "CLOUDFLARE_SOURCE", "FLAG",
    "client_ip", "edge", "is_cloudflare", "parse",
]
