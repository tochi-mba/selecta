"""Unit tests for infra/staging/window.py."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime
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
    assert (
        window.validate_staging_name("selecta-db-staging", kind="database") == "selecta-db-staging"
    )
    with pytest.raises(window.StagingWindowError):
        window.validate_staging_service_name("selecta-api")
    with pytest.raises(window.StagingWindowError):
        window.validate_staging_service_name("selecta-api-production")
    with pytest.raises(window.StagingWindowError):
        window.validate_staging_name("selecta-db-production", kind="database")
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
        if req.get_method() == "GET" and "/services?" in req.full_url:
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
        if req.get_method() == "GET" and "/postgres?" in req.full_url:
            return _FakeResponse(
                [
                    {
                        "postgres": {
                            "id": "dpg-123",
                            "name": "selecta-db-staging",
                            "status": "suspended",
                            "suspended": "suspended",
                        }
                    }
                ]
            )
        return _FakeResponse(None)

    client = window.RenderClient("rnd_test", opener=fake_opener)
    db = client.find_postgres_by_name("selecta-db-staging")
    assert db.postgres_id == "dpg-123"
    assert db.status == "suspended"

    svc = client.find_service_by_name("selecta-api-staging")
    assert svc.service_id == "srv-123"
    assert svc.suspended == "suspended"

    client.resume_postgres(db)
    client.resume_service(svc)
    client.restart_service(svc)
    client.suspend_service(svc)
    client.suspend_postgres(db)

    assert calls == [
        ("GET", "https://api.render.com/v1/postgres?name=selecta-db-staging&limit=20"),
        ("GET", "https://api.render.com/v1/services?name=selecta-api-staging&limit=20"),
        ("POST", "https://api.render.com/v1/postgres/dpg-123/resume"),
        ("POST", "https://api.render.com/v1/services/srv-123/resume"),
        ("POST", "https://api.render.com/v1/services/srv-123/restart"),
        ("POST", "https://api.render.com/v1/services/srv-123/suspend"),
        ("POST", "https://api.render.com/v1/postgres/dpg-123/suspend"),
    ]


def test_run_window_wakes_db_before_services_and_suspends_in_reverse() -> None:
    events: list[str] = []
    slept: list[float] = []
    polls = 0

    class _FakeClient:
        def resume_postgres(self, db: Any) -> None:
            events.append(f"resume_db:{db.name}")

        def get_postgres(self, postgres_id: str) -> Any:
            nonlocal polls
            polls += 1
            events.append(f"poll_db:{polls}")
            status = "available" if polls >= 2 else "unavailable"
            return window.RenderDatabase(postgres_id, "selecta-db-staging", status, "not_suspended")

        def resume_service(self, svc: Any) -> None:
            events.append(f"resume:{svc.name}")

        def restart_service(self, svc: Any) -> None:
            events.append(f"restart:{svc.name}")

        def suspend_service(self, svc: Any) -> None:
            events.append(f"suspend:{svc.name}")

        def suspend_postgres(self, db: Any) -> None:
            events.append(f"suspend_db:{db.name}")

    databases = [window.RenderDatabase("dpg-1", "selecta-db-staging", "suspended", "suspended")]
    services = [
        window.RenderService("srv-1", "selecta-api-staging", "suspended"),
        window.RenderService("srv-2", "selecta-gateway-staging", "not_suspended"),
    ]
    logs: list[str] = []
    window.run_window(
        _FakeClient(),  # type: ignore[arg-type]
        services,
        databases=databases,
        hours=5.0,
        restart=True,
        wait_ready=False,
        sleep_fn=slept.append,
        now_fn=lambda: datetime(2026, 12, 9, 18, 0, 0, tzinfo=UTC),
        out=logs.append,
    )

    assert slept == [5.0, 18000.0]
    assert events == [
        "resume_db:selecta-db-staging",
        "poll_db:1",
        "poll_db:2",
        "resume:selecta-api-staging",
        "restart:selecta-gateway-staging",
        "suspend:selecta-api-staging",
        "suspend:selecta-gateway-staging",
        "suspend_db:selecta-db-staging",
    ]
    assert any("2026-12-09 23:00:00 UTC" in line for line in logs)


def test_run_window_dry_run_makes_no_mutating_calls() -> None:
    called = False

    class _FailClient:
        def resume_postgres(self, db: Any) -> None:
            nonlocal called
            called = True

        def resume_service(self, svc: Any) -> None:
            nonlocal called
            called = True

        def suspend_service(self, svc: Any) -> None:
            nonlocal called
            called = True

        def suspend_postgres(self, db: Any) -> None:
            nonlocal called
            called = True

    databases = [window.RenderDatabase("dpg-1", "selecta-db-staging", "suspended", "suspended")]
    services = [window.RenderService("srv-1", "selecta-api-staging", "suspended")]
    logs: list[str] = []
    window.run_window(
        _FailClient(),  # type: ignore[arg-type]
        services,
        databases=databases,
        hours=5.0,
        wait_ready=False,
        out=logs.append,
        dry_run=True,
    )
    assert not called
    assert any("[dry-run]" in line for line in logs)
