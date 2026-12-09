"""Unit tests for infra/staging/window.py."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "infra" / "staging" / "window.py"
SPEC = importlib.util.spec_from_file_location("staging_window", MODULE_PATH)
assert SPEC and SPEC.loader
window = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = window
SPEC.loader.exec_module(window)


class _FakeResponse:
    def __init__(self, body: Any, status: int = 200) -> None:
        self.status = status
        self._raw = b"" if body is None else json.dumps(body).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_validate_staging_service_name_rejects_production() -> None:
    assert window.validate_staging_service_name("selecta-api-staging") == "selecta-api-staging"
    with pytest.raises(window.StagingWindowError):
        window.validate_staging_service_name("selecta-api")
    with pytest.raises(window.StagingWindowError):
        window.validate_staging_service_name("selecta-api-production")
    with pytest.raises(window.StagingWindowError):
        window.validate_staging_service_name("")


def test_resolve_api_key_prefers_env_then_vault() -> None:
    assert window.resolve_api_key(env={"RENDER_API_KEY": "rnd_env"}) == "rnd_env"
    assert window.resolve_api_key(env={"SELECTA_RENDER_API_KEY": "rnd_sel"}) == "rnd_sel"
    assert (
        window.resolve_api_key(
            env={},
            vault_loader=lambda env_name: {"RENDER_API_KEY": f"rnd_{env_name}"},
        )
        == "rnd_staging"
    )
    with pytest.raises(window.StagingWindowError):
        window.resolve_api_key(env={}, vault_loader=lambda _: {})


def test_render_client_discover_wake_restart_and_suspend() -> None:
    calls: list[tuple[str, str]] = []

    def fake_opener(req: Any, timeout: float) -> _FakeResponse:
        calls.append((req.get_method(), req.full_url))
        if req.get_method() == "GET":
            return _FakeResponse(
                [
                    {
                        "service": {
                            "id": "srv-123",
                            "name": "selecta-api-staging",
                            "suspended": "suspended",
                        }
                    }
                ]
            )
        return _FakeResponse(None)

    client = window.RenderClient("rnd_test", opener=fake_opener)
    svc = client.find_service_by_name("selecta-api-staging")
    assert svc.service_id == "srv-123"
    assert svc.suspended == "suspended"

    client.resume_service(svc)
    client.restart_service(svc)
    client.suspend_service(svc)

    assert calls == [
        ("GET", "https://api.render.com/v1/services?name=selecta-api-staging&limit=20"),
        ("POST", "https://api.render.com/v1/services/srv-123/resume"),
        ("POST", "https://api.render.com/v1/services/srv-123/restart"),
        ("POST", "https://api.render.com/v1/services/srv-123/suspend"),
    ]


def test_run_window_wakes_sleeps_and_suspends() -> None:
    events: list[str] = []
    slept: list[float] = []

    class _FakeClient:
        def resume_service(self, svc: Any) -> None:
            events.append(f"resume:{svc.name}")

        def restart_service(self, svc: Any) -> None:
            events.append(f"restart:{svc.name}")

        def suspend_service(self, svc: Any) -> None:
            events.append(f"suspend:{svc.name}")

    services = [
        window.RenderService("srv-1", "selecta-api-staging", "suspended"),
        window.RenderService("srv-2", "selecta-gateway-staging", "not_suspended"),
    ]
    logs: list[str] = []
    window.run_window(
        _FakeClient(),  # type: ignore[arg-type]
        services,
        hours=5.0,
        restart=True,
        wait_ready=False,
        sleep_fn=slept.append,
        now_fn=lambda: datetime(2026, 12, 9, 18, 0, 0, tzinfo=timezone.utc),
        out=logs.append,
    )

    assert slept == [18000.0]
    assert events == [
        "resume:selecta-api-staging",
        "restart:selecta-gateway-staging",
        "suspend:selecta-api-staging",
        "suspend:selecta-gateway-staging",
    ]
    assert any("2026-12-09 23:00:00 UTC" in line for line in logs)


def test_run_window_dry_run_makes_no_mutating_calls() -> None:
    called = False

    class _FailClient:
        def resume_service(self, svc: Any) -> None:
            nonlocal called
            called = True

        def suspend_service(self, svc: Any) -> None:
            nonlocal called
            called = True

    services = [window.RenderService("srv-1", "selecta-api-staging", "suspended")]
    logs: list[str] = []
    window.run_window(
        _FailClient(),  # type: ignore[arg-type]
        services,
        hours=5.0,
        wait_ready=False,
        out=logs.append,
        dry_run=True,
    )
    assert not called
    assert any("[dry-run]" in line for line in logs)
