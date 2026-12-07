"""The engine store on a Desktop library file: its stamp, its migrations and its store.

A library (`selecta.sqlite`) has two version records while the engine's tables move slice by
slice. The rule that keeps them from disagreeing:

1. `PRAGMA user_version` still versions the hand-made schema (`db.SCHEMA` and the start-up steps
   in `db.connect`), exactly as before. Those steps always run first.
2. `engine_version` (an Alembic version table) versions the engine tables, on the library chain
   in `library_migrations`. Its first revision, the baseline, is "the hand-made schema at local
   schema 3" and runs no DDL; a file is stamped there only once its `user_version` is at least
   `LOCAL_SCHEMA_VERSION`, after the upgrade backup, and the slices' migrations run on top.
3. "Does this file need upgrading?" has one answer, `local_upgrade.upgrade_needed`: yes when its
   `user_version` is behind, or, with `core.engine_store` on, when its engine stamp is missing or
   behind this app's head, or when a table the chain adopted (`ADOPTED`) is gone or was made again
   by the hand-made schema without its `workspace_id`. The upgrade backup, `db.connect`'s fast
   path and the migration all ask that one question, so no path can migrate without a backup or
   skip a migration it needs.

A stamp this app doesn't know is a newer app's file: it is left alone, as `user_version` never
moves a newer file back. `user_version` is removed only once every slice has moved.

With `core.engine_store` off, nothing here runs: no stamp, no table, no column.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from functools import cache
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine
from sqlalchemy.pool import QueuePool

from selecta.config import Settings
from selecta.engine_store import EngineStore
from selecta.persistence import LOCAL_WORKSPACE, make_engine
from selecta.persistence.migrate import alembic_config
from selecta.storage.artifacts import LocalArtifactStore

VERSION_TABLE = "engine_version"
BASELINE = "lib0001baseline"
HERE = Path(__file__).parent / "library_migrations"

# Every table the library chain adopts or makes, each with its `workspace_id`; a test holds this
# equal to what the chain leaves on a new file. A file can lose one only by hand or by damage, and
# then `db.connect`'s hand-made schema makes it again with its own columns alone (or, for a table
# only the chain makes, nothing does), so every store read of it would fail: such a file is
# behind, and `bring_forward` adopts the table again (T-20261126-6a7f).
ADOPTED = (
    "ratings",
    "songs",
    "analysis",
    "lyrics",
    "song_overrides",
    "seams",
    "seam_attestations",
    "seam_history",
    "seam_verdicts",
    "queue",
    "drafts",
    "preferences",
    "playback_skips",
    "song_requests",
    "request_bridge_approvals",
    "request_marks",
    "request_routes",
    "seam_book",
    "discovery_comparisons",
    "listening_methods",
    "listening_quality",
    "listening_trials",
    "listening_responses",
    "lucy_conversations",
    "lucy_messages",
    "lucy_turns",
    "lucy_runs",
    "lucy_events",
    "lucy_proposals",
    "lucy_revisions",
    "lucy_approvals",
    "lucy_commits",
    "lucy_memory",
    "lucy_permissions",
    "listening_events",
)
# How many of them are there with the column. SQLite keeps each table's CREATE statement with
# every column added since, and of these tables only an adopted one's names `workspace_id`. One
# statement on the schema SQLite already holds, so `db.connect`'s fast path can ask it each time.
_ADOPTED_THERE = (
    # only ? marks are joined in
    "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' "  # noqa: S608
    f"AND name IN ({', '.join('?' * len(ADOPTED))}) AND instr(sql, 'workspace_id') > 0"
)


class LibraryNotReady(RuntimeError):
    """The file isn't a library on the current hand-made schema, so it can't be stamped."""


def _config(connection=None) -> Config:
    return alembic_config(HERE, connection)


@cache
def head() -> str:
    """The newest library revision this app knows."""
    found = ScriptDirectory.from_config(_config()).get_current_head()
    if found is None:
        raise RuntimeError("The library migrations have no head.")
    return found


@cache
def known() -> frozenset[str]:
    """Every library revision this app knows, to tell a newer app's stamp from an older one."""
    script = ScriptDirectory.from_config(_config())
    return frozenset(rev.revision for rev in script.walk_revisions("base", "heads"))


@cache
def includes(stamp: str, revision: str) -> bool:
    """Whether a file stamped at `stamp` has had `revision` (False for a stamp this app doesn't
    know)."""
    if stamp not in known():
        return False
    script = ScriptDirectory.from_config(_config())
    return any(rev.revision == revision for rev in script.iterate_revisions(stamp, "base"))


def stamp_of(conn: sqlite3.Connection) -> str | None:
    """The engine stamp on an open library connection, or None when it has none. A connection
    `db.connect` opened keeps it once it is at head (`db.LibraryConnection`), which no app's
    step ever moves back, so each store call on it does not read it again."""
    kept = getattr(conn, "engine_stamp", None)
    if kept is not None:
        return kept
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (VERSION_TABLE,)
    ).fetchone()
    if has_table is None:
        return None
    row = conn.execute(f"SELECT version_num FROM {VERSION_TABLE}").fetchone()  # noqa: S608 - a constant
    stamp = None if row is None else str(row[0])
    if stamp is not None and stamp == head():
        _keep(conn, "engine_stamp", stamp)
    return stamp


def _keep(conn: sqlite3.Connection, name: str, value: object) -> None:
    try:
        setattr(conn, name, value)
    except AttributeError:  # a plain sqlite3 connection keeps nothing
        pass


def behind(conn: sqlite3.Connection) -> bool:
    """True when the engine tables need a migration: no stamp yet, an older one, or a table the
    chain adopted that is gone or lacks its `workspace_id` (a newer app's stamp never is)."""
    stamp = stamp_of(conn)
    if stamp is None:
        return True
    if stamp not in known():
        return False
    return stamp != head() or not _all_adopted(conn)


def _all_adopted(conn: sqlite3.Connection | sa.Connection) -> bool:
    """Whether every table in `ADOPTED` is there with its `workspace_id`."""
    if isinstance(conn, sqlite3.Connection):
        there = conn.execute(_ADOPTED_THERE, ADOPTED).fetchone()[0]
    else:
        there = conn.exec_driver_sql(_ADOPTED_THERE, ADOPTED).scalar_one()
    return int(there) == len(ADOPTED)


# One engine per library file. It keeps a few idle connections (T-20261125-ecd7): opening one
# per read cost milliseconds on Windows, which a page of songs or a plan of hundreds paid per
# song. A nested read takes another connection, never the one in use. Anything that replaces
# or removes the file calls `forget` first, which closes them (a restore does, `backup`).
POOL_SIZE = 4
_engines: dict[str, Engine] = {}
_stores: dict[str, EngineStore] = {}
_engines_lock = threading.Lock()


def _key(path: Path | str) -> str:
    return os.path.normcase(os.path.abspath(path))


def engine_for(path: Path | str) -> Engine:
    key = _key(path)
    with _engines_lock:
        engine = _engines.get(key)
        if engine is None:
            engine = make_engine(
                f"sqlite:///{Path(key).as_posix()}",
                poolclass=QueuePool,
                pool_size=POOL_SIZE,
                max_overflow=-1,
            )
            _engines[key] = engine
        return engine


def store_for(path: Path | str) -> EngineStore:
    """The local workspace's store on this library file: one per file, made once, since a page
    or a plan asks for it per song."""
    key = _key(path)
    with _engines_lock:
        store = _stores.get(key)
    if store is None:
        store = EngineStore(engine_for(path), LOCAL_WORKSPACE, library=True)
        with _engines_lock:
            store = _stores.setdefault(key, store)
    return store


def artifacts_for(settings: Settings) -> LocalArtifactStore:
    """Desktop's artifact store: files under the home's `artifacts` folder, by key. Features
    written with the flag on live here (`engine_store.songs.features_key`); the older
    `features/{song_id}.npz` files stay where they are and are read as the fallback."""
    return LocalArtifactStore(settings.home / "artifacts")


def path_of(conn: sqlite3.Connection) -> Path:
    """The file an open library connection reads, so a slice can reach the same file's store.
    A connection `db.connect` opened knows it already."""
    kept = getattr(conn, "library_path", None)
    if kept is not None:
        return kept
    for row in conn.execute("PRAGMA database_list"):
        if row[1] == "main" and row[2]:
            path = Path(row[2])
            _keep(conn, "library_path", path)
            return path
    raise LibraryNotReady("This connection is not to a library file.")


def store_of(conn: sqlite3.Connection) -> EngineStore:
    """The store on the same file as `conn`. It is another connection: a read through it sees
    the last commit, never `conn`'s uncommitted writes, and never waits for `conn`'s lock. A
    caller that writes through it must not hold a write transaction open on `conn`, or the
    store's write would wait behind its own caller."""
    return store_for(path_of(conn))


def store_past(conn: sqlite3.Connection, revision: str) -> EngineStore | None:
    """The store on `conn`'s file for a slice that moved onto the store at `revision`, or None
    for that slice's old path: `core.engine_store` off, `conn` holding writes a store write would
    wait behind, the file not past `revision`, or no library there to read. The one answer the
    slices (listening, requests, discovery, library rows) share."""
    from selecta import flags

    if not flags.on("core.engine_store") or conn.in_transaction:
        return None
    try:
        stamp = stamp_of(conn)
        if stamp is None or not includes(stamp, revision):
            return None
        return store_of(conn)
    except (LibraryNotReady, sqlite3.Error):
        return None


def bring_forward(path: Path | str) -> str | None:
    """Stamp a library at the baseline if it has no stamp, then run the library migrations to
    head, in one transaction. Returns the stamp it ends on.

    A table the chain adopted that is gone, or was made again without its `workspace_id`, is
    adopted again: every revision adds only what is missing, so the whole chain runs once more
    from the baseline, in the same transaction, and leaves every other table as it was.

    Call only after `db.connect` has taken the upgrade backup and run the hand-made steps. A
    newer app's stamp is left as it is.
    """
    with engine_for(path).begin() as connection:
        context = MigrationContext.configure(connection, opts={"version_table": VERSION_TABLE})
        stamp = context.get_current_revision()
        if stamp is not None and stamp not in known():
            return stamp
        if stamp is None:
            _check_baseline(connection)
            command.stamp(_config(connection), BASELINE)
        command.upgrade(_config(connection), "head")
        if not _all_adopted(connection):
            command.stamp(_config(connection), BASELINE, purge=True)
            command.upgrade(_config(connection), "head")
        return MigrationContext.configure(
            connection, opts={"version_table": VERSION_TABLE}
        ).get_current_revision()


def _check_baseline(connection: sa.Connection) -> None:
    from selecta.local_upgrade import LOCAL_SCHEMA_VERSION

    version = int(connection.exec_driver_sql("PRAGMA user_version").scalar_one())
    tables = set(sa.inspect(connection).get_table_names())
    if version < LOCAL_SCHEMA_VERSION or not {"songs", "ratings"} <= tables:
        raise LibraryNotReady(
            f"Only a library on local schema {LOCAL_SCHEMA_VERSION} can be stamped at the "
            f"baseline; this file is on {version}."
        )


def forget(path: Path | str) -> None:
    """Drop this file's engine and close its idle connections, for a file that is being
    replaced or removed."""
    with _engines_lock:
        engine = _engines.pop(_key(path), None)
        _stores.pop(_key(path), None)
    if engine is not None:
        engine.dispose()


__all__ = [
    "ADOPTED",
    "BASELINE",
    "VERSION_TABLE",
    "LibraryNotReady",
    "artifacts_for",
    "behind",
    "bring_forward",
    "engine_for",
    "forget",
    "head",
    "includes",
    "stamp_of",
    "store_for",
    "store_of",
]
