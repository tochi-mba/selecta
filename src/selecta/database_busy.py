"""A Cloud request that found the database busy answers 503 `database_busy`, not a crash.

Only SQLite (the dev stack's Cloud API) has one lock for the whole database: a write waits up to
its busy timeout (`persistence.make_engine`, 30 s) for the writer ahead of it and then fails
with `database is locked`. During a folder import with two browsers signed in that happened 66
times in a few minutes (T-20261125-6696), each a 500 with a traceback. It is a wait, not a
fault: the answer is 503 with `Retry-After`, which the import's own retry (`web/src/media/
journalledImport.ts`, any 5xx) and every other caller treat as "try again shortly", and the log
says so in one line a minute. PostgreSQL locks rows, never the database, so it never raises this.
"""

from __future__ import annotations

import logging
import sqlite3
import time

import sqlalchemy as sa
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

log = logging.getLogger(__name__)
RETRY_AFTER_S = 5
LOG_EVERY_S = 60.0
_last_logged = [0.0]
_since_logged = [0]


def is_locked(error: BaseException) -> bool:
    """Whether `error` is SQLite's `database is locked` (or `busy`), however it was wrapped."""
    original = getattr(error, "orig", error)
    return isinstance(original, sqlite3.OperationalError) and (
        "database is locked" in str(original) or "database is busy" in str(original)
    )


def answer() -> JSONResponse:
    return JSONResponse(
        {"detail": {"code": "database_busy",
                    "message": "SelectaDJ is busy for a moment. Try again shortly."}},
        status_code=503,
        headers={"Retry-After": str(RETRY_AFTER_S)},
    )


def install(app: FastAPI) -> None:
    @app.exception_handler(sa.exc.OperationalError)
    async def database_busy(request: Request, error: sa.exc.OperationalError):
        if not is_locked(error):
            raise error
        _since_logged[0] += 1
        now = time.monotonic()
        if now - _last_logged[0] >= LOG_EVERY_S:
            log.warning("The database was busy: %s request(s) answered 503 database_busy, "
                        "latest %s %s", _since_logged[0], request.method, request.url.path)
            _last_logged[0], _since_logged[0] = now, 0
        return answer()


__all__ = ["RETRY_AFTER_S", "answer", "install", "is_locked"]
