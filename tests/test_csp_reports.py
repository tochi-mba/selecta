"""The site's Content-Security-Policy reports reach the Cloud API (T-20261124-7d84).

`web/public/_headers` sends the policy report-only, with `report-uri` naming both API hosts; each
API counts only reports from its own site, on a metric, and keeps nothing else.
"""

from __future__ import annotations

import json

import pytest
from cloud_helpers import make_cloud_app
from fastapi import FastAPI
from fastapi.testclient import TestClient

from selecta import csp_reports, flags, ratelimit
from selecta.observability import metrics

SITE = "https://app.test"


@pytest.fixture
def counted(monkeypatch) -> list[dict[str, str]]:
    seen: list[dict[str, str]] = []

    def add(name: str, amount: float = 1, **labels: str) -> None:
        if name == "selecta_csp_reports_total":
            seen.append(labels)

    monkeypatch.setattr(metrics, "add", add)
    return seen


def _client() -> TestClient:
    app = FastAPI()
    csp_reports.install(app, allowed_origins=(SITE,))
    return TestClient(app)


def _report(page: str, broke: str, what: str) -> dict:
    return {"csp-report": {"document-uri": page, "effective-directive": broke,
                           "violated-directive": broke, "blocked-uri": what,
                           "script-sample": "secret()", "disposition": "report"}}


def test_a_report_from_our_own_site_is_counted_by_directive_and_what_was_blocked(counted):
    http = _client()
    body = _report(f"{SITE}/mix/abc123?token=x", "script-src-elem",
                   "https://evil.example/x.js?id=1")
    sent = http.post("/api/csp-report", content=json.dumps(body).encode(),
                     headers={"content-type": "application/csp-report"})
    assert sent.status_code == 204
    assert counted == [{"directive": "script-src-elem", "blocked": "evil.example"}]


def test_a_report_from_another_site_is_ignored(counted):
    http = _client()
    for page in ("https://selectadj.app/", "http://localhost:5173/", "not a page"):
        sent = http.post("/api/csp-report", json=_report(page, "img-src", "data"))
        assert sent.status_code == 204
    assert counted == []


def test_the_reporting_api_format_is_read_too(counted):
    body = [
        {"type": "csp-violation", "url": f"{SITE}/library",
         "body": {"documentURL": f"{SITE}/library", "effectiveDirective": "style-src-attr",
                  "blockedURL": "inline", "disposition": "report"}},
        {"type": "deprecation", "body": {}},
    ]
    sent = _client().post("/api/csp-report", json=body,
                          headers={"content-type": "application/reports+json"})
    assert sent.status_code == 204
    assert counted == [{"directive": "style-src-attr", "blocked": "inline"}]


@pytest.mark.parametrize(("what", "named"), [
    ("inline", "inline"),
    ("eval", "eval"),
    ("", "none"),
    ("data", "data"),
    ("blob:https://app.test/1", "blob"),
    ("chrome-extension://abcdef/inject.js", "extension"),
    ("moz-extension", "extension"),
    (f"{SITE}/assets/x.js", "self"),
    ("https://cdn.example:8443/a/b?c=d", "cdn.example"),
    ("javascript", "other"),
])
def test_what_was_blocked_is_named_without_a_path_or_query(what, named):
    assert csp_reports.blocked(what, SITE, csp_reports.Hosts()) == named


def test_made_up_hosts_cannot_grow_the_metric_without_end():
    hosts = csp_reports.Hosts(cap=2)
    names = [hosts.name(f"h{n}.example") for n in range(4)]
    assert names == ["h0.example", "h1.example", "other-host", "other-host"]
    assert hosts.name("h0.example") == "h0.example"
    assert csp_reports.directive("script-src 'self'") == "script-src"
    assert csp_reports.directive("made-up") == "other"


def test_a_large_or_unreadable_body_is_refused(counted):
    http = _client()
    big = b"[" + b" " * csp_reports.MAX_BYTES + b"]"
    assert http.post("/api/csp-report", content=big).status_code == 413
    assert http.post("/api/csp-report", content=b"{not json").status_code == 400
    assert counted == []


def test_the_route_is_held_per_address_by_its_own_bucket():
    rule = ratelimit._strict("/api/csp-report", "POST")
    assert rule is not None and rule.name == "csp_report"
    assert rule.per_minute == 60


def test_the_cloud_app_takes_reports_signed_out_and_the_flag_turns_the_route_off(tmp_path,
                                                                                counted):
    app, engine, _verifier = make_cloud_app(tmp_path)
    try:
        http = TestClient(app)
        body = _report(f"{SITE}/", "img-src", "https://pics.example/a.png")
        assert http.post("/api/csp-report", json=body).status_code == 204
        assert counted == [{"directive": "img-src", "blocked": "pics.example"}]
        flags.use(f"-{csp_reports.FLAG}")
        try:
            refused = http.post("/api/csp-report", json=body)
            assert (refused.status_code, refused.json()["code"]) == (403, "flag_off")
        finally:
            flags.use(None)
        assert len(counted) == 1
    finally:
        engine.dispose()
