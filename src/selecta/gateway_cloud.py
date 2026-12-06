"""Standalone Cloud worker gateway application factory.

The gateway shares the Cloud database and storage adapters, but has its own process and host
allowlist. It does not load WorkOS or customer API configuration and never starts local workers.
"""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from sqlalchemy.engine import Engine
from starlette.middleware.trustedhost import TrustedHostMiddleware

from selecta.admin.state import DbWorkControls
from selecta.billing.plans import validate_catalogue
from selecta.business.weight import business_policy
from selecta.flags.rules import RulesCache
from selecta.observability import errors, metrics, tracing
from selecta.persistence import make_engine
from selecta.persistence.listen import PgListener
from selecta.persistence.migrate import head as migration_head
from selecta.persistence.migrate import schema_state
from selecta.work import cloud_ports, gateway_api
from selecta.work.store import JobStore


class GatewayConfigurationError(RuntimeError):
    """The isolated worker gateway lacks a required deployment setting."""


def register_upload_checks(engine: Engine, store: JobStore) -> None:
    """Apply `upload.check` results in the transaction that marks the job succeeded, and the
    `song.tags` results that name songs uploaded before tags were read (`name_from_tags`)."""
    from selecta.storage import api as storage_api
    from selecta.storage import name_from_tags, upload_checks

    def uploads():
        client = storage_api._r2_client()
        return storage_api.uploads_for(client), client

    store.register_applier(upload_checks.JOB_TYPE, upload_checks.applier(engine, store, uploads))
    store.register_applier(name_from_tags.JOB_TYPE, name_from_tags.applier(engine))


def _csv(name: str) -> tuple[str, ...]:
    return tuple(value.strip() for value in os.environ.get(name, "").split(",") if value.strip())


def create_gateway_app(*, engine: Engine | None = None) -> FastAPI:
    """Build a production worker gateway with scoped tokens and signed R2 object URLs."""
    validate_catalogue()
    database_url = os.environ.get("SELECTA_GATEWAY_DATABASE_URL") or os.environ.get(
        "SELECTA_DATABASE_URL", ""
    )
    if not database_url.startswith(("postgresql://", "postgresql+psycopg://")):
        raise GatewayConfigurationError("The worker gateway requires a PostgreSQL database URL.")
    allowed_hosts = _csv("SELECTA_GATEWAY_ALLOWED_HOSTS")
    if not allowed_hosts or "*" in allowed_hosts:
        raise GatewayConfigurationError(
            "Set SELECTA_GATEWAY_ALLOWED_HOSTS to explicit gateway hostnames."
        )
    token_secret = os.environ.get("SELECTA_WORKER_TOKEN_SECRET", "")
    bootstrap_token = os.environ.get("SELECTA_WORKER_BOOTSTRAP_TOKEN", "")
    if len(token_secret.encode()) < 32 or len(bootstrap_token.encode()) < 32:
        raise GatewayConfigurationError(
            "Worker token and bootstrap secrets must each contain at least 32 bytes."
        )

    owns_engine = engine is None
    engine = engine or make_engine(database_url, pool_pre_ping=True)

    rules = RulesCache(engine, max_age=5.0)
    # Rule changes reach the gateway's claim checks on commit, not on the next 5 s check.
    listener = PgListener.for_engine(engine)
    if listener is not None:
        rules.listen(listener)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if listener is not None:
            listener.start()
        yield
        if listener is not None:
            listener.stop()
        if owns_engine:
            engine.dispose()

    app = FastAPI(
        title="SelectaDJ Worker Gateway", docs_url=None, redoc_url=None, lifespan=lifespan
    )
    app.state.database_engine = engine
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))
    tracing.install(app, "gateway")
    tracing.configure_from_environment("gateway")
    errors.configure_from_environment("gateway")
    metrics.configure_from_environment("gateway")
    app.state.flag_rules = rules
    store = JobStore(
        engine,
        business_policy(),  # ADR-0448 business tiers; other plans unchanged
        entitlements=cloud_ports.CloudJobEntitlements(engine),
        flags=cloud_ports.CloudJobFlags(engine, rules),
        verifier=cloud_ports.R2OutputVerifier(),
        controls=DbWorkControls(),
    )
    store.trace_service = "gateway"
    app.state.job_store = store
    # a worker's upload check is kept or refused here, as its job succeeds (storage.upload_checks)
    register_upload_checks(engine, store)
    gateway_api.install_routes(
        app,
        store=store,
        token_secret=token_secret,
        bootstrap_token=bootstrap_token,
        sign_inputs=lambda job: cloud_ports.signed_inputs(job, engine),
        output_prefix_for=cloud_ports.output_prefix,
        sign_outputs=lambda attempt, names: cloud_ports.signed_outputs(store, attempt, names),
    )

    @app.get("/api/status")
    def status():
        return {"service": "worker-gateway", "status": "ok"}

    @app.get("/api/ready")
    async def ready():
        # Render's health check, as on the API: off the request threads, the migrations read
        # once, and a database a newer release migrated still counts as ready during its deploy.
        try:
            state, current = await asyncio.to_thread(schema_state, engine)
        except Exception as error:
            raise HTTPException(status_code=503, detail={"code": "database_unavailable"}) from error
        if state == "behind":
            raise HTTPException(
                status_code=503,
                detail={"code": "migrations_pending", "current": current, "head": migration_head()},
            )
        # `build`: the commit the image was built from, as on the API's /api/ready
        return {
            "service": "worker-gateway",
            "status": "ready",
            "schema": current,
            "build": os.environ.get("SELECTA_BUILD"),
        }

    return app


__all__ = ["GatewayConfigurationError", "create_gateway_app"]
