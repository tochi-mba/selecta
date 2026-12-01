"""Local-only API for Selecta's browser interface.

The browser never decodes an original file. It gets each song as the same samples analysis and
rendering used, at the level the mix uses, plus finished seams, and joins them on its audio clock.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import sqlite3
import threading
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from fastapi import FastAPI, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from selecta import flags, mix
from selecta.api_common import (
    LOCAL_HOSTS,
    OPERATIONS_KEPT,
    FreshFiles,
    _Background,
)
from selecta.backup import BackupError, activate_pending_restore
from selecta.config import Settings, load_settings
from selecta.flags import guard as flag_guard
from selecta.operation_log import FinishedOperations
from selecta.routes.discover import add_routes as discover_routes
from selecta.routes.edit import add_routes as edit_routes
from selecta.routes.exports import add_routes as exports_routes
from selecta.routes.helpers import add_routes as helpers_routes
from selecta.routes.library import add_routes as library_routes
from selecta.routes.lucy import add_routes as lucy_routes
from selecta.routes.mixes import add_routes as mixes_routes
from selecta.routes.song_requests import add_routes as song_requests_routes
from selecta.routes.system import add_routes as system_routes
from selecta.seams import (
    SeamStore,
)

__all__ = ["FreshFiles", "_Background", "create_app", "serve"]

# What the page's operationId() makes: a lowercase kind, then a random UUID or a time and counter.
SAFE_OPERATION = re.compile(r"[a-z]{1,32}-[A-Za-z0-9-]{1,96}")


def create_app(
    settings: Settings | None = None,
    web_dir: Path | None = None,
    prepare_links: bool = False,
    durable: bool | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    flags.effective()  # a mistake in SELECTA_FLAGS stops the start, rather than a request later

    settings.home.mkdir(parents=True, exist_ok=True)
    restore_problem = None
    try:
        # Apply a validated restore only before database connections or
        # render/analysis workers start; never replace an active SQLite file.
        if activate_pending_restore(settings) and flags.on("core.engine_store"):
            # a restored file may be older than this app: bring its engine tables forward now,
            # after the upgrade backup, before anything reads them
            from selecta import db

            db.connect(settings.db_path).close()
    except (BackupError, OSError) as problem:
        restore_problem = str(problem)
        if not settings.db_path.exists():
            raise

    app = FastAPI(title="SelectaDJ", docs_url="/api/docs")

    @app.get("/api/health", include_in_schema=False)
    def health() -> dict[str, str]:
        """A cheap local readiness probe: no SQLite, models, cache or render work."""
        return {"service": "selecta-local", "status": "ok"}

    trace = os.environ.get("SELECTA_DEV_STARTUP") == "1"
    started_at = time.monotonic()

    def progress(stage: str) -> None:
        if trace:
            print(f"[BOOT] +{time.monotonic() - started_at:.1f}s {stage}", flush=True)

    progress("Loading persisted transition metadata...")
    # SC-0394-04: with core.durable_local_jobs, the app's own workers (`selecta web`) take their
    # work from the job store in the home, and seams, analysis and exports are read from it
    if durable is None:
        durable = prepare_links and flags.on("core.durable_local_jobs")
    work = durable_exports = None
    if durable:
        from selecta.workers import local_app

        work, store, background, durable_exports = local_app.build(settings)
    else:
        store = SeamStore(settings)
    progress("Transition metadata loaded; clearing incomplete render states...")
    store.forget_unfinished()  # no worker is running yet, so nothing can be under way
    progress("Constructing background worker controller...")
    if not durable:
        background = _Background(settings.home)

    # Operation names are not permission to replay an unrelated command. Bind
    # each name to the exact route and body that first used it.
    # Kept on disk too, so a retry after a restart gets the first answer (T0256).
    finished_operations = FinishedOperations(settings.home / "operations", OPERATIONS_KEPT)

    running_operations: dict[str, asyncio.Event] = {}
    active_fingerprints: dict[str, str] = {}

    # what happened to the last few, for diagnostics: only the kind of thing, never what it named
    recent_operations: deque[dict] = deque(maxlen=20)

    ctx = SimpleNamespace(
        settings=settings,
        store=store,
        background=background,
        recent_operations=recent_operations,
        restore_problem=restore_problem,
        work=work,
        durable_exports=durable_exports,
    )
    progress("Registering helper and library routes...")
    helpers_routes(app, ctx)
    library_routes(app, ctx)
    progress("Registering mix and system routes...")
    mixes_routes(app, ctx)
    system_routes(app, ctx)
    # before edit's /api/exports/{name}, or that would answer for /api/exports/jobs
    exports_routes(app, ctx)
    edit_routes(app, ctx)
    song_requests_routes(app, ctx)
    discover_routes(app, ctx)
    lucy_routes(app, ctx)
    progress("All routes registered; configuring middleware...")
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    connect = ctx.connect
    ranked_links = ctx.ranked_links
    watch_for_new_songs = ctx.watch_for_new_songs

    @app.get("/api/ready", include_in_schema=False)
    def ready():
        """Local SQLite check without loading every song or transition."""
        if not settings.db_path.is_file():
            return JSONResponse(
                {"detail": "Local library database is not initialized"}, status_code=503
            )
        try:
            connection = sqlite3.connect(
                settings.db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5
            )
            try:
                row = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='songs'"
                ).fetchone()
            finally:
                connection.close()
        except (sqlite3.Error, OSError) as problem:
            return JSONResponse({"detail": type(problem).__name__}, status_code=503)
        if row is None:
            return JSONResponse({"detail": "Local library schema is not ready"}, status_code=503)
        return {"service": "selecta-local", "status": "ready"}

    @app.middleware("http")
    async def same_operation_once(request, call_next):
        """Something important sent twice, because the first answer got lost, gets the first answer
        back instead of being done again."""
        operation = request.headers.get("x-operation-id")
        if not operation or request.method != "POST":
            return await call_next(request)
        if len(operation) > 128:
            return JSONResponse({"detail": "Operation ID is too long."}, status_code=400)
        identity = b"\0".join(
            (
                request.method.encode(),
                request.url.path.encode(),
                request.url.query.encode(),
                await request.body(),
            )
        )
        fingerprint = hashlib.sha256(identity).hexdigest()
        # A loop, not an if: when a try fails, every waiting retry wakes, and only the first may
        # run it again; the rest wait for that rerun instead of doing the change once each.
        while operation in running_operations:
            if active_fingerprints.get(operation) != fingerprint:
                return JSONResponse(
                    {"detail": "That operation ID already belongs to a different action."},
                    status_code=409,
                )
            await running_operations[operation].wait()
        kind = operation.split("-", 1)[0]
        # T0244: the page's own operation id ties its request to this outcome. It is the random id
        # the page made up, so it names nothing; anything else is left out rather than echoed.
        traced = {"operation": operation} if SAFE_OPERATION.fullmatch(operation) else {}
        echo = {"x-operation-id": operation} if traced else {}
        known = finished_operations.get(operation)
        if known is not None:
            if known[2] != fingerprint:
                return JSONResponse(
                    {"detail": "That operation ID already belongs to a different action."},
                    status_code=409,
                )
            recent_operations.append({"kind": kind, "status": known[0], "repeat": True, **traced})
            return Response(
                known[1], status_code=known[0], media_type="application/json", headers=echo
            )
        running_operations[operation] = asyncio.Event()
        active_fingerprints[operation] = fingerprint
        try:
            response = await call_next(request)
            body = b"".join([chunk async for chunk in response.body_iterator])
            recent_operations.append(
                {"kind": kind, "status": response.status_code, "repeat": False, **traced}
            )
            if response.status_code < 500:
                finished_operations.remember(operation, (response.status_code, body, fingerprint))
        finally:
            running_operations.pop(operation).set()
            active_fingerprints.pop(operation, None)
        return Response(
            body,
            status_code=response.status_code,
            headers={
                **{k: v for k, v in response.headers.items() if k.lower() != "content-length"},
                **echo,
            },
        )

    @app.middleware("http")
    async def what_you_saw_is_what_you_change(request, call_next):
        """Most edits to a mix say which position they mean. If the mix has changed since the page
        last looked, that could be a different song, so it stops and says so."""
        order = request.headers.get("x-mix-order")
        if order is None or request.method == "GET":
            return await call_next(request)
        # Replaying an accepted operation must return its original result, even
        # though the first successful mutation changed the queue order.
        operation = request.headers.get("x-operation-id")
        if operation and (operation in finished_operations or operation in running_operations):
            return await call_next(request)
        # Export jobs persist across server restarts. A retried operation that
        # already created a frozen job must recover that exact job even if the
        # audible mix changed since its original submission.
        if (
            operation
            and request.method == "POST"
            and request.url.path == "/api/exports/jobs"
            and ctx.has_export_operation(operation)
        ):
            return await call_next(request)
        draft = request.query_params.get("draft")
        try:
            with connect() as conn:
                items = mix._items(conn, int(draft) if draft else None)
        except (ValueError, mix.NoSuchDraft):
            return await call_next(request)
        if order != ",".join(str(item[0]) for item in items):
            return JSONResponse(
                {
                    "detail": "This mix has just changed, so nothing was done.",
                    "code": "mix_changed",
                },
                status_code=409,
            )
        return await call_next(request)

    # runs straight after local_only: middleware added later runs earlier
    flag_guard.install(app)

    @app.middleware("http")
    async def local_only(request, call_next):
        host = request.headers.get("host", "").split(":")[0]
        if host not in LOCAL_HOSTS:
            return JSONResponse({"detail": "SelectaDJ is local only"}, status_code=403)
        origin = request.headers.get("origin")
        if request.method not in {"GET", "HEAD", "OPTIONS"} and origin:
            if urlsplit(origin).hostname not in LOCAL_HOSTS:
                return JSONResponse({"detail": "SelectaDJ is local only"}, status_code=403)
        return await call_next(request)

    if prepare_links:
        threading.Thread(target=watch_for_new_songs, daemon=True).start()

    if prepare_links and flags.on("core.engine_store"):
        # one gentle pass filling the songs' content hashes, which never re-analyses anything
        from selecta.engine_store import song_hashes

        song_hashes.start_in_background(settings.db_path)
        # the seam files' records into the seam tables: repeatable, and it changes no file
        from selecta.engine_store import seam_import

        seam_import.start_in_background(settings.db_path, settings.home)

    if prepare_links:
        store.prepare_links = True
        store.start()

        def warm_up() -> None:
            """Load the library and lyric links now, so the first tap on a mix doesn't wait."""
            with connect() as conn:
                ranked_links(conn)

        threading.Thread(target=warm_up, daemon=True).start()

    if work is not None:
        local_app.start(app, work)

    progress("Starting optional workers and setting up static assets...")
    root = web_dir or Path(__file__).parents[2] / "web" / "dist"

    if root.exists():
        app.mount("/", FreshFiles(directory=root, html=True), name="web")
    progress("Application initialization complete.")
    return app


def serve() -> FastAPI:
    """The app as `selecta web` runs it; only local mode starts local workers."""
    from selecta.modes import Mode, current_mode

    if current_mode() is Mode.CLOUD:
        from selecta.api_cloud import create_cloud_app

        return create_cloud_app()

    from selecta.homes import gather_if_needed

    trace = os.environ.get("SELECTA_DEV_STARTUP") == "1"
    started = time.monotonic()

    def progress(message: str) -> None:
        if trace:
            print(f"[BOOT] {message}", flush=True)

    settings = load_settings()
    if trace and os.environ.get("SELECTA_DEV_ISOLATED") == "1":
        progress("Isolated development data: skipping legacy folder migration.")
    else:
        progress("Checking existing SelectaDJ data and prior installation folders...")
        if trace:
            gather_if_needed(settings.home, progress=progress)
        else:
            gather_if_needed(settings.home)
    progress(f"Data check finished after {time.monotonic() - started:.1f}s.")
    progress("Checking local database schema and first-run migrations...")
    from selecta import db

    connection = db.connect(settings.db_path)
    connection.close()
    progress("SQLite schema ready.")
    progress("Preparing routes, persisted transitions and background workers...")
    application = create_app(settings=settings, prepare_links=True)
    progress(f"API factory completed after {time.monotonic() - started:.1f}s.")
    return application
