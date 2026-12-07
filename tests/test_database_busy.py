"""SQLite's whole-database lock answers 503 `database_busy`, and the health check never waits
for it (T-20261125-6696)."""

from __future__ import annotations

import sqlite3
import threading

import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from selecta import database_busy
from selecta.persistence import make_engine, migrate, transaction


def _app(error: Exception) -> TestClient:
    app = FastAPI()
    database_busy.install(app)

    @app.post("/api/thing")
    def thing():
        raise error

    return TestClient(app, raise_server_exceptions=False)


def _wrapped(text: str) -> sa.exc.OperationalError:
    return sa.exc.OperationalError("BEGIN IMMEDIATE", {}, sqlite3.OperationalError(text))


def test_a_locked_database_answers_503_with_retry_after():
    answer = _app(_wrapped("database is locked")).post("/api/thing")
    assert answer.status_code == 503
    assert answer.headers["retry-after"] == str(database_busy.RETRY_AFTER_S)
    assert answer.json()["detail"]["code"] == "database_busy"


def test_any_other_database_error_is_still_a_server_error():
    answer = _app(_wrapped("no such table: songs")).post("/api/thing")
    assert answer.status_code == 500
    assert not database_busy.is_locked(_wrapped("no such table: songs"))
    assert database_busy.is_locked(sqlite3.OperationalError("database is locked"))


def test_the_readiness_read_does_not_wait_for_a_writer(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'busy.sqlite'}")
    read: list = []
    try:
        with transaction(engine) as conn:  # BEGIN IMMEDIATE: holds the write lock
            conn.exec_driver_sql("CREATE TABLE held (x INTEGER)")
            reader = threading.Thread(target=lambda: read.append(migrate.current(engine)),
                                      daemon=True)
            reader.start()
            reader.join(5)  # an immediate begin would wait the whole 30 s busy timeout
            assert not reader.is_alive()
        assert read == [None]
    finally:
        engine.dispose()
