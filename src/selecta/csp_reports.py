"""Content-Security-Policy reports from the site's own pages (T-20261124-7d84).

`web/public/_headers` sends the site's full policy as `Content-Security-Policy-Report-Only`:
browsers block nothing and report what the policy would have blocked to `POST /api/csp-report`
on both API hosts (one `_headers` file serves staging and production). A week of real use with
no reports for our own pages is the sign the owner waits for before the policy is enforced.

**Whose reports count.** Only a report whose page is one of this API's own site origins
(`SELECTA_ALLOWED_ORIGINS`), so the staging API ignores production pages and the other way
round. A browser extension that injects a script into our page is reported too; it is counted
as `extension`, so it can be told apart from our own code.

**What is kept.** Nothing is stored. Each report adds one to `selecta_csp_reports_total` by the
directive it broke and what was blocked: `inline`, `eval`, `self`, a scheme such as `data`, or
the host of a blocked address (no path, no query; at most `MAX_HOSTS` hosts per process, then
`other-host`, so a stream of made-up hosts cannot grow the metric). The first report of each kind
in a process is also logged with the page's first path segment. The person, the address that sent
it, the full page address and any sample of the blocked code are never kept.

**Limits.** A body over `MAX_BYTES` is refused with 413; `ratelimit` holds the route to 60
reports a minute per address. The flag is `cloud.csp_reports`; off, the route answers flag_off and
browsers keep logging the reports in their own console.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Iterable, Iterator
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from selecta.observability import metrics

log = logging.getLogger(__name__)

FLAG = "cloud.csp_reports"
PATH = "/api/csp-report"
MAX_BYTES = 16_384
MAX_HOSTS = 50
MAX_LOGGED = 200
KEYWORDS = frozenset({"inline", "eval", "wasm-eval", "trusted-types-policy", "trusted-types-sink"})
SCHEMES = frozenset({"data", "blob", "filesystem", "about", "ws", "wss"})
DIRECTIVES = frozenset({
    "default-src", "script-src", "script-src-elem", "script-src-attr", "style-src",
    "style-src-elem", "style-src-attr", "img-src", "font-src", "media-src", "connect-src",
    "worker-src", "manifest-src", "form-action", "frame-src", "child-src", "frame-ancestors",
    "object-src", "base-uri", "require-trusted-types-for", "trusted-types",
})


def _origin(url: str) -> str | None:
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return None
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{parts.hostname}{port}"


def _page(url: str) -> str:
    """The page's first path segment only: `/library`, never an id or a query."""
    first = urlsplit(url.strip()).path.strip("/").split("/", 1)[0]
    return f"/{first[:40]}"


def directive(value: str) -> str:
    name = (value or "").strip().lower().split(" ", 1)[0]
    return name if name in DIRECTIVES else "other"


class Hosts:
    """The blocked hosts this process has named in its metric, at most `MAX_HOSTS`."""

    def __init__(self, cap: int = MAX_HOSTS) -> None:
        self._seen: set[str] = set()
        self._cap = cap
        self._lock = threading.Lock()

    def name(self, host: str) -> str:
        with self._lock:
            if host in self._seen or len(self._seen) < self._cap:
                self._seen.add(host)
                return host
        return "other-host"


def blocked(value: str, page_origin: str, hosts: Hosts) -> str:
    """What was blocked, in words that carry no path, query or personal detail."""
    text = (value or "").strip().lower()
    if not text:
        return "none"
    if text in KEYWORDS:
        return text
    scheme = text.split(":", 1)[0] if ":" in text else text
    if scheme.endswith("-extension"):
        return "extension"
    if scheme in SCHEMES:
        return scheme
    origin = _origin(text)
    if origin is None:
        return "other"
    if origin == page_origin:
        return "self"
    return hosts.name(urlsplit(origin).hostname or "other")


def violations(body: object) -> Iterator[tuple[str, str, str]]:
    """(page address, directive, blocked address) for each report in a body, in either format:
    `report-uri`'s `{"csp-report": {...}}` or the Reporting API's list of `csp-violation`s."""
    if isinstance(body, dict) and isinstance(body.get("csp-report"), dict):
        report = body["csp-report"]
        yield (str(report.get("document-uri", "")),
               str(report.get("effective-directive") or report.get("violated-directive") or ""),
               str(report.get("blocked-uri", "")))
        return
    if isinstance(body, list):
        for entry in body[:20]:
            if not isinstance(entry, dict) or entry.get("type") != "csp-violation":
                continue
            report = entry.get("body")
            if isinstance(report, dict):
                yield (str(report.get("documentURL") or entry.get("url") or ""),
                       str(report.get("effectiveDirective", "")),
                       str(report.get("blockedURL", "")))


class Reports:
    """Counts the reports from `origins` and logs the first of each kind."""

    def __init__(self, origins: Iterable[str]) -> None:
        self.origins = frozenset(origin.rstrip("/") for origin in origins)
        self.hosts = Hosts()
        self._logged: set[tuple[str, str, str]] = set()
        self._lock = threading.Lock()

    def take(self, body: object) -> int:
        counted = 0
        for page, broke, what in violations(body):
            origin = _origin(page)
            if origin is None or origin not in self.origins:
                continue
            kind = (directive(broke), blocked(what, origin, self.hosts))
            metrics.add("selecta_csp_reports_total", directive=kind[0], blocked=kind[1])
            counted += 1
            key = (*kind, _page(page))
            with self._lock:
                first = key not in self._logged and len(self._logged) < MAX_LOGGED
                if first:
                    self._logged.add(key)
            if first:
                log.warning("csp.report directive=%s blocked=%s page=%s", *key)
        return counted


async def _read(request: Request) -> bytes | None:
    """The body, or None when it is over `MAX_BYTES`."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BYTES:
        return None
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BYTES:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def install(app: FastAPI, *, allowed_origins: Iterable[str]) -> Reports:
    """Mount `POST /api/csp-report`. Returns the counter, for tests."""
    reports = Reports(allowed_origins)

    @app.post("/api/csp-report", status_code=204, include_in_schema=False)
    async def csp_report(request: Request) -> Response:
        raw = await _read(request)
        if raw is None:
            return JSONResponse({"detail": {"code": "report_too_large"}}, status_code=413)
        try:
            body = json.loads(raw or b"null")
        except ValueError:
            return JSONResponse({"detail": {"code": "report_unreadable"}}, status_code=400)
        reports.take(body)
        return Response(status_code=204)

    return reports


__all__ = ["FLAG", "MAX_BYTES", "PATH", "Reports", "blocked", "directive", "install",
           "violations"]
