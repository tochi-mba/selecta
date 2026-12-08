"""Helpers that test_worker_gateway_api.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI

from selecta.persistence import make_engine, migrate
from selecta.work.gateway_api import install_routes
from selecta.work.store import JobStore

TOKEN_SECRET = "test-worker-token-secret-that-is-long-enough"


BOOTSTRAP = "test-worker-bootstrap-token-that-is-long-enough"


@pytest.fixture(name="gateway")
def fixture_gateway(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'gateway.sqlite'}")
    migrate.upgrade(engine)
    store = JobStore(engine)
    app = FastAPI()
    install_routes(
        app,
        store=store,
        token_secret=TOKEN_SECRET,
        bootstrap_token=BOOTSTRAP,
        allowed_pools=frozenset({"cpu-light"}),
    )
    try:
        yield app, store
    finally:
        engine.dispose()
