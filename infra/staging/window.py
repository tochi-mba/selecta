"""Run SelectaDJ staging on Render for a timed window, then suspend it.

Usage examples:
    python infra/staging/window.py run --hours 5
    python infra/staging/window.py run --hours 5 --restart
    python infra/staging/window.py wake
    python infra/staging/window.py sleep
    python infra/staging/window.py status
    python infra/staging/window.py run --hours 5 --dry-run

Safety:
    Only resources whose names end with ``-staging`` (by default the staging
    PostgreSQL database and three staging services declared in
    ``infra/render/render.yaml``) are ever targeted. Production resources are
    refused.

Credentials:
    Reads ``RENDER_API_KEY`` (or ``SELECTA_RENDER_API_KEY``) from the
    environment, falling back to the local ``setup_cloud.py`` staging vault.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

RENDER_API_BASE = "https://api.render.com/v1"
DEFAULT_STAGING_DATABASES: tuple[str, ...] = ("selecta-db-staging",)
DEFAULT_STAGING_SERVICES: tuple[str, ...] = (
    "selecta-api-staging",
    "selecta-gateway-staging",
    "selecta-maintain-staging",
)
DEFAULT_READY_URL = "https://api.staging.selectadj.app/api/ready"
DEFAULT_READY_URLS: tuple[str, ...] = (
    "https://api.staging.selectadj.app/api/ready",
    "https://gateway.staging.selectadj.app/api/ready",
)
DEFAULT_HOURS = 5.0


class StagingWindowError(RuntimeError):
    """Raised when configuration, guardrails, or Render API calls fail."""


@dataclass(frozen=True)
class RenderService:
    service_id: str
    name: str
    suspended: str = "unknown"


@dataclass(frozen=True)
class RenderDatabase:
    postgres_id: str
    name: str
    status: str = "unknown"
    suspended: str = "unknown"


def validate_staging_name(name: str, *, kind: str = "resource") -> str:
    """Refuse any resource name that is not explicitly a staging resource."""
    cleaned = name.strip()
    if not cleaned or not cleaned.endswith("-staging"):
        raise StagingWindowError(
            f"Refusing non-staging {kind} {name!r}: only '*-staging' resources are allowed."
        )
    return cleaned


def validate_staging_service_name(name: str) -> str:
    """Refuse any service name that is not explicitly a staging service."""
    return validate_staging_name(name, kind="service")


def resolve_api_key(
    env: dict[str, str] | None = None,
    vault_loader: Callable[[str], dict[str, str]] | None = None,
) -> str:
    """Resolve a Render API key from env or the local staging setup_cloud vault."""
    source = os.environ if env is None else env
    for key in ("RENDER_API_KEY", "SELECTA_RENDER_API_KEY"):
        value = source.get(key, "").strip()
        if value:
            return value

    loader = vault_loader
    if loader is None:
        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        try:
            import setup_cloud  # type: ignore[import-not-found]

            loader = setup_cloud.load_values
        except ImportError:
            loader = None

    if loader is not None:
        try:
            vault = loader("staging")
            for key in ("RENDER_API_KEY", "SELECTA_RENDER_API_KEY"):
                value = str(vault.get(key, "")).strip()
                if value:
                    return value
        except (OSError, ValueError, KeyError, RuntimeError):
            pass

    raise StagingWindowError(
        "No Render API key found. Set RENDER_API_KEY (or SELECTA_RENDER_API_KEY) "
        "in your environment, or save it via `python setup_cloud.py --group Infrastructure`."
    )


class RenderClient:
    """Minimal stdlib HTTP client for Render's v1 service & Postgres lifecycle endpoints."""

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = RENDER_API_BASE,
        opener: Callable[[urllib.request.Request, float], Any] | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._opener = opener
        self._timeout = timeout

    def _request(self, method: str, path: str) -> Any:
        url = f"{self._base_url}{path}"
        req = urllib.request.Request(
            url,
            method=method,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            if self._opener is not None:
                resp = self._opener(req, self._timeout)
            else:
                resp = urllib.request.urlopen(req, timeout=self._timeout)
            with resp:
                raw = resp.read().decode("utf-8").strip()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace").strip()
            raise StagingWindowError(
                f"Render API {method} {path} failed with HTTP {exc.code}: {detail}"
            ) from exc
        except urllib.error.URLError as exc:
            raise StagingWindowError(
                f"Render API {method} {path} failed: {exc.reason}"
            ) from exc

    def find_service_by_name(self, name: str) -> RenderService:
        safe_name = validate_staging_service_name(name)
        query = urllib.parse.urlencode({"name": safe_name, "limit": 20})
        payload = self._request("GET", f"/services?{query}")
        if not isinstance(payload, list):
            raise StagingWindowError(f"Unexpected Render response when looking up {safe_name!r}.")
        for item in payload:
            svc = item.get("service", item) if isinstance(item, dict) else {}
            if svc.get("name") == safe_name and svc.get("id"):
                return RenderService(
                    service_id=str(svc["id"]),
                    name=safe_name,
                    suspended=str(svc.get("suspended", "unknown")),
                )
        raise StagingWindowError(f"Staging service {safe_name!r} was not found in Render.")

    def find_postgres_by_name(self, name: str) -> RenderDatabase:
        safe_name = validate_staging_name(name, kind="database")
        query = urllib.parse.urlencode({"name": safe_name, "limit": 20})
        payload = self._request("GET", f"/postgres?{query}")
        if not isinstance(payload, list):
            raise StagingWindowError(
                f"Unexpected Render response when looking up database {safe_name!r}."
            )
        for item in payload:
            pg = item.get("postgres", item) if isinstance(item, dict) else {}
            if pg.get("name") == safe_name and pg.get("id"):
                return RenderDatabase(
                    postgres_id=str(pg["id"]),
                    name=safe_name,
                    status=str(pg.get("status", "unknown")),
                    suspended=str(pg.get("suspended", "unknown")),
                )
        raise StagingWindowError(f"Staging database {safe_name!r} was not found in Render.")

    def get_postgres(self, postgres_id: str) -> RenderDatabase:
        payload = self._request("GET", f"/postgres/{postgres_id}")
        if not isinstance(payload, dict):
            raise StagingWindowError(f"Unexpected Render response for database {postgres_id!r}.")
        pg = payload.get("postgres", payload)
        return RenderDatabase(
            postgres_id=str(pg.get("id", postgres_id)),
            name=validate_staging_name(str(pg.get("name", "")), kind="database"),
            status=str(pg.get("status", "unknown")),
            suspended=str(pg.get("suspended", "unknown")),
        )

    def resume_postgres(self, db: RenderDatabase) -> None:
        validate_staging_name(db.name, kind="database")
        self._request("POST", f"/postgres/{db.postgres_id}/resume")

    def suspend_postgres(self, db: RenderDatabase) -> None:
        validate_staging_name(db.name, kind="database")
        self._request("POST", f"/postgres/{db.postgres_id}/suspend")

    def resume_service(self, service: RenderService) -> None:
        validate_staging_service_name(service.name)
        self._request("POST", f"/services/{service.service_id}/resume")

    def restart_service(self, service: RenderService) -> None:
        validate_staging_service_name(service.name)
        self._request("POST", f"/services/{service.service_id}/restart")

    def suspend_service(self, service: RenderService) -> None:
        validate_staging_service_name(service.name)
        self._request("POST", f"/services/{service.service_id}/suspend")


def wait_for_ready(
    url: str,
    *,
    timeout_s: float = 180.0,
    interval_s: float = 5.0,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
    opener: Callable[[urllib.request.Request, float], Any] | None = None,
) -> bool:
    """Poll a staging readiness endpoint until HTTP 200 or timeout."""
    deadline = clock_fn() + timeout_s
    while True:
        req = urllib.request.Request(url, method="GET")
        try:
            resp = (
                opener(req, 10.0)
                if opener is not None
                else urllib.request.urlopen(req, timeout=10.0)
            )
            with resp:
                if getattr(resp, "status", 200) == 200:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        if clock_fn() >= deadline:
            return False
        sleep_fn(interval_s)


def wait_for_databases_available(
    client: RenderClient,
    databases: list[RenderDatabase],
    *,
    timeout_s: float = 180.0,
    interval_s: float = 5.0,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
    out: Callable[[str], None] = print,
) -> None:
    """Wait until every staging Postgres instance reports status=available."""
    deadline = clock_fn() + timeout_s
    pending = {db.postgres_id: db for db in databases}
    while pending:
        for pg_id in list(pending):
            current = client.get_postgres(pg_id)
            if current.status == "available" and current.suspended == "not_suspended":
                out(f"[ready] database {current.name} ({current.postgres_id}) is available.")
                del pending[pg_id]
        if not pending:
            return
        if clock_fn() >= deadline:
            names = ", ".join(db.name for db in pending.values())
            raise StagingWindowError(
                f"Timed out waiting for staging database(s) to become available: {names}"
            )
        sleep_fn(interval_s)


def resolve_services(
    client: RenderClient,
    service_names: tuple[str, ...],
) -> list[RenderService]:
    return [
        client.find_service_by_name(validate_staging_service_name(name)) for name in service_names
    ]


def resolve_databases(
    client: RenderClient,
    database_names: tuple[str, ...],
) -> list[RenderDatabase]:
    return [
        client.find_postgres_by_name(validate_staging_name(name, kind="database"))
        for name in database_names
    ]


def wake_staging(
    client: RenderClient,
    services: list[RenderService],
    *,
    databases: list[RenderDatabase] = (),  # type: ignore[assignment]
    restart: bool = False,
    wait_db: bool = True,
    dry_run: bool = False,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
    out: Callable[[str], None] = print,
) -> None:
    resumed_dbs: list[RenderDatabase] = []
    for db in databases:
        if db.suspended == "not_suspended" and db.status == "available":
            out(f"[ok] database {db.name} ({db.postgres_id}) already available")
            continue
        if dry_run:
            out(f"[dry-run] Would resume database {db.name} ({db.postgres_id})")
            continue
        client.resume_postgres(db)
        out(f"[ok] resumed database {db.name} ({db.postgres_id})")
        resumed_dbs.append(db)

    if resumed_dbs and wait_db and not dry_run:
        out("[wait] Waiting for staging database(s) to become available before waking services...")
        wait_for_databases_available(
            client,
            resumed_dbs,
            sleep_fn=sleep_fn,
            clock_fn=clock_fn,
            out=out,
        )

    for svc in services:
        action = "restart" if (restart and svc.suspended == "not_suspended") else "resume"
        if dry_run:
            out(f"[dry-run] Would {action} {svc.name} ({svc.service_id})")
            continue
        if action == "restart":
            client.restart_service(svc)
        else:
            client.resume_service(svc)
        out(f"[ok] {action}d {svc.name} ({svc.service_id})")


def sleep_staging(
    client: RenderClient,
    services: list[RenderService],
    *,
    databases: list[RenderDatabase] = (),  # type: ignore[assignment]
    dry_run: bool = False,
    out: Callable[[str], None] = print,
) -> None:
    for svc in services:
        if dry_run:
            out(f"[dry-run] Would suspend {svc.name} ({svc.service_id})")
            continue
        client.suspend_service(svc)
        out(f"[ok] suspended {svc.name} ({svc.service_id})")

    for db in databases:
        if dry_run:
            out(f"[dry-run] Would suspend database {db.name} ({db.postgres_id})")
            continue
        client.suspend_postgres(db)
        out(f"[ok] suspended database {db.name} ({db.postgres_id})")


def run_window(
    client: RenderClient,
    services: list[RenderService],
    *,
    databases: list[RenderDatabase] = (),  # type: ignore[assignment]
    hours: float,
    restart: bool = False,
    wait_ready: bool = True,
    ready_url: str | None = None,
    ready_urls: tuple[str, ...] = DEFAULT_READY_URLS,
    dry_run: bool = False,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
    now_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
    out: Callable[[str], None] = print,
) -> None:
    if hours <= 0:
        raise StagingWindowError("--hours must be greater than 0.")

    wake_staging(
        client,
        services,
        databases=databases,
        restart=restart,
        dry_run=dry_run,
        sleep_fn=sleep_fn,
        clock_fn=clock_fn,
        out=out,
    )

    urls = (ready_url,) if ready_url else ready_urls
    if wait_ready and not dry_run:
        for url in urls:
            out(f"[wait] Waiting for {url} ...")
            if wait_for_ready(url, sleep_fn=sleep_fn, clock_fn=clock_fn):
                out(f"[ready] {url} is online.")
            else:
                out(f"[warn] {url} did not return 200 within the wait timeout; continuing window.")

    duration_s = hours * 3600.0
    sleep_at = now_fn() + timedelta(seconds=duration_s)
    sleep_str = sleep_at.strftime("%Y-%m-%d %H:%M:%S UTC")
    out(f"[window] Staging will stay online for {hours:g}h until {sleep_str}.")

    if dry_run:
        out(f"[dry-run] Would sleep {duration_s:.0f}s then suspend staging.")
        sleep_staging(client, services, databases=databases, dry_run=True, out=out)
        return

    try:
        sleep_fn(duration_s)
    except KeyboardInterrupt:
        out("[interrupt] Interrupted early; suspending staging now...")
    sleep_staging(client, services, databases=databases, dry_run=False, out=out)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Wake SelectaDJ staging on Render for a timed window, then suspend it."
    )
    parser.add_argument(
        "--service",
        action="append",
        dest="services",
        help=(
            "Staging service name(s) to target (must end with '-staging'). "
            "Defaults to all 3 staging services."
        ),
    )
    parser.add_argument(
        "--database",
        action="append",
        dest="databases",
        help=(
            "Staging Postgres database name(s) to target (must end with '-staging'). "
            "Defaults to selecta-db-staging."
        ),
    )
    parser.add_argument(
        "--no-databases",
        action="store_true",
        help="Skip resuming/suspending the staging Postgres database.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would happen without calling Render mutating endpoints.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_cmd = sub.add_parser("run", help="Wake staging, wait for --hours, then suspend it.")
    run_cmd.add_argument(
        "--hours",
        type=float,
        default=DEFAULT_HOURS,
        help="Hours to keep staging online (default: 5).",
    )
    run_cmd.add_argument(
        "--restart", action="store_true", help="Restart services that are already running."
    )
    run_cmd.add_argument(
        "--no-wait-ready", action="store_true", help="Skip polling /api/ready after waking."
    )
    run_cmd.add_argument("--ready-url", default=None, help="Override readiness URL to poll.")

    wake_cmd = sub.add_parser(
        "wake", help="Resume (or restart) staging databases and services immediately."
    )
    wake_cmd.add_argument(
        "--restart", action="store_true", help="Restart services that are already running."
    )

    sub.add_parser("sleep", help="Suspend staging services and databases immediately.")
    sub.add_parser(
        "status", help="Show current Render suspend status of staging databases and services."
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    service_names = tuple(args.services) if args.services else DEFAULT_STAGING_SERVICES
    database_names: tuple[str, ...] = (
        ()
        if args.no_databases
        else (tuple(args.databases) if args.databases else DEFAULT_STAGING_DATABASES)
    )
    for name in service_names:
        validate_staging_service_name(name)
    for name in database_names:
        validate_staging_name(name, kind="database")

    try:
        api_key = resolve_api_key()
        client = RenderClient(api_key)
        databases = resolve_databases(client, database_names)
        services = resolve_services(client, service_names)

        if args.command == "status":
            for db in databases:
                print(f"{db.name} ({db.postgres_id}): status={db.status} suspended={db.suspended}")
            for svc in services:
                print(f"{svc.name} ({svc.service_id}): suspended={svc.suspended}")
        elif args.command == "wake":
            wake_staging(
                client, services, databases=databases, restart=args.restart, dry_run=args.dry_run
            )
        elif args.command == "sleep":
            sleep_staging(client, services, databases=databases, dry_run=args.dry_run)
        elif args.command == "run":
            run_window(
                client,
                services,
                databases=databases,
                hours=args.hours,
                restart=args.restart,
                wait_ready=not args.no_wait_ready,
                ready_url=args.ready_url,
                dry_run=args.dry_run,
            )
    except StagingWindowError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
