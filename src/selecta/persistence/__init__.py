"""One schema for both runtime modes: SQLite on the local app, PostgreSQL in the cloud (ADR-0393).

Every new table is declared with SQLAlchemy Core on `metadata` below, in the package that owns it
(`selecta/work/schema.py`, `selecta/usage/schema.py`, ...), and Alembic migrations are generated
from that one definition. Tenant-owned tables carry `workspace_id`; on the local app that is always
`LOCAL_WORKSPACE`.

Conventions every table follows, so the same code runs on both databases:

- Ids are strings: `new_id()` gives a time-ordered UUIDv7, so ids sort by creation time.
- Times that leases, deadlines and retries compare are epoch seconds in a double-precision column,
  read from the database's own clock with `db_now()`. Worker clocks are never trusted.
- Writes happen inside `transaction()`. On PostgreSQL it sets the row-level-security workspace for
  that transaction only (`set_config(..., true)`), which is safe through a transaction-mode pooler.
  On SQLite every write transaction starts with `BEGIN IMMEDIATE`, so two writers queue instead of
  deadlocking when a read lock would have to become a write lock.
- Row locks: `lock_rows(select)` adds `FOR UPDATE SKIP LOCKED` on PostgreSQL. SQLite has no row
  locks; `BEGIN IMMEDIATE` already makes each write transaction exclusive, so the select is
  returned unchanged.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.sql import Select

LOCAL_WORKSPACE = "local"
# An execution option: `engine.execution_options(selecta_deferred_read=True)` makes SQLite begin
# that engine's transactions deferred instead of immediate. Only `EngineStore.read()` sets it.
DEFERRED_READ = "selecta_deferred_read"

# Stable constraint names, so Alembic can find and change them on both databases.
NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata = sa.MetaData(naming_convention=NAMING)

# Column types shared by every table.
Id = sa.String(36)
Epoch = sa.Float(precision=53)


def row_by_id(conn: Connection, table: sa.Table, row_id: str,
              workspace_id: str | None = None) -> sa.RowMapping | None:
    """The row of `table` with this `id`, only inside `workspace_id` when one is given; None
    when there is none."""
    inside = [] if workspace_id is None else [table.c.workspace_id == workspace_id]
    query = sa.select(table).where(*inside, table.c.id == row_id)
    return conn.execute(query).mappings().first()


def update_in_workspace(conn: Connection, table: sa.Table, workspace_id: str, row_id: str,
                        **values) -> None:
    """Set `values` on the row of `table` with this `id` in `workspace_id` (none elsewhere)."""
    conn.execute(
        table.update()
        .where(table.c.workspace_id == workspace_id, table.c.id == row_id)
        .values(**values)
    )


def insert_ignore(
    conn: Connection, table: sa.Table, values: Mapping[str, Any], conflict: Sequence[str]
) -> bool:
    """Insert one row unless one with the same `conflict` columns exists. True when inserted.

    `ON CONFLICT DO NOTHING` on both engines, so a duplicate never aborts a PostgreSQL
    transaction the way a caught IntegrityError would. Whether a row went in is read from
    `RETURNING`, not the row count: psycopg reports -1 for this statement under SQLAlchemy 2.1.
    """
    from sqlalchemy.dialects import postgresql, sqlite  # only where a row is written

    if conn.dialect.name == "postgresql":
        statement = postgresql.insert(table)
    elif conn.dialect.name == "sqlite":
        statement = sqlite.insert(table)
    else:
        raise RuntimeError(f"Unsupported database: {conn.dialect.name}")
    statement = (
        statement.values(**values)
        .on_conflict_do_nothing(index_elements=list(conflict))
        .returning(*table.primary_key.columns)
    )
    return conn.execute(statement).first() is not None


def cascade_id(name: str, target: str) -> sa.Column:
    """A required, indexed id column that belongs to the row at `target` (`"table.id"`) and is
    deleted with it."""
    return sa.Column(
        name, Id, sa.ForeignKey(target, ondelete="CASCADE"), nullable=False, index=True
    )


def organisation_tenant() -> list[sa.Column]:
    """The two indexed columns of a table an organisation owns: its `workspace_id` (the tenant
    the isolation policy checks) and its `organisation_id`."""
    return [
        sa.Column("workspace_id", Id, nullable=False, index=True),
        sa.Column("organisation_id", Id, nullable=False, index=True),
    ]


def one_of(column: str, values: Iterable[str | int]) -> str:
    """A CHECK constraint's text, `column IN ('a', 'b')` (or `IN (60, 3600)` for whole numbers),
    for a column holding one of a fixed set of values. The one builder every schema module uses;
    a migration keeps its own frozen copy, so a change here never changes a migration
    (tests/test_smell_guards.py fails on a new copy). The values are the code's own constants,
    never user text; a quote inside a word is doubled, as SQL spells it."""

    def literal(value: str | int) -> str:
        if isinstance(value, str):
            return "'" + value.replace("'", "''") + "'"
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
        raise TypeError(f"A CHECK value must be a word or a whole number, not {value!r}.")

    return f"{column} IN ({', '.join(literal(value) for value in values)})"


def missing_table(error: BaseException) -> bool:
    """Whether a database error says a table is not there: SQLite's "no such table", PostgreSQL's
    "does not exist" (UndefinedTable). Desktop creates some tables only when first used, so a
    read that finds none answers with its empty default; any other error is a real fault."""
    message = str(error).lower()
    return "no such table" in message or "does not exist" in message or "undefinedtable" in message


def new_id() -> str:
    """A UUIDv7 as text: 48 bits of milliseconds, then randomness, so ids sort by creation time."""
    millis = int(time.time() * 1000) & ((1 << 48) - 1)
    rand = secrets.randbits(74)
    high = (millis << 80) | (0x7 << 76) | ((rand >> 62) << 64)
    value = high | (0b10 << 62) | (rand & ((1 << 62) - 1))
    text = f"{value:032x}"
    return f"{text[:8]}-{text[8:12]}-{text[12:16]}-{text[16:20]}-{text[20:]}"


def make_engine(url: str, **options) -> Engine:
    """An engine for `sqlite:///path` or `postgresql+psycopg://...`, set up as described above."""
    if url.startswith("sqlite"):
        engine = sa.create_engine(
            url, connect_args={"check_same_thread": False, "timeout": 30}, **options
        )

        @sa.event.listens_for(engine, "connect")
        def _sqlite_setup(dbapi_connection, _record) -> None:
            # Let SQLAlchemy, not pysqlite, decide when transactions begin.
            dbapi_connection.isolation_level = None
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA cache_size=-64000")
            cursor.execute("PRAGMA temp_store=MEMORY")
            cursor.execute("PRAGMA mmap_size=268435456")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()

        @sa.event.listens_for(engine, "begin")
        def _sqlite_begin(connection) -> None:
            # A read that asked for it starts deferred, so it never queues for the write lock;
            # in WAL it reads the last commit while a writer works.
            if connection.get_execution_options().get(DEFERRED_READ):
                connection.exec_driver_sql("BEGIN")
            else:
                connection.exec_driver_sql("BEGIN IMMEDIATE")

        return engine
    options.setdefault("pool_pre_ping", True)
    options.setdefault("pool_size", int(os.environ.get("SELECTA_DB_POOL_SIZE", "20")))
    options.setdefault("max_overflow", int(os.environ.get("SELECTA_DB_MAX_OVERFLOW", "20")))
    options.setdefault("pool_recycle", int(os.environ.get("SELECTA_DB_POOL_RECYCLE", "1800")))
    return sa.create_engine(url, **options)


def database_url(home: os.PathLike | str | None = None) -> str:
    """`SELECTA_DATABASE_URL` when set (the cloud), else a SQLite file in the local home."""
    configured = os.environ.get("SELECTA_DATABASE_URL")
    if configured:
        return configured
    if home is None:
        from selecta.config import default_home

        home = default_home()
    return f"sqlite:///{os.fspath(home)}/selecta.sqlite"


def is_postgres(connection: Connection) -> bool:
    return connection.dialect.name == "postgresql"


@contextlib.contextmanager
def transaction(engine: Engine, workspace_id: str | None = None) -> Iterator[Connection]:
    """One transaction, committed on success and rolled back on error.

    With `workspace_id`, PostgreSQL's row-level security sees and writes only that workspace's
    rows for the rest of this transaction, even if a query forgets its filter. Cross-workspace
    work (maintenance, the scheduler, webhooks, sign-in) passes `None`: the policy treats a
    transaction that names no workspace as a system transaction and lets it through. An empty
    id would read as "no workspace" too, so it is refused rather than widening the scope.

    `after_commit(connection, callback)` runs `callback` once this transaction has committed, and
    never if it rolls back: for caches that must only ever hold committed data.
    """
    if workspace_id is not None and not workspace_id:
        raise ValueError("workspace_id must be a workspace id or None, never empty")
    callbacks: list[Callable[[], None]] = []
    with engine.begin() as connection:
        connection.info[AFTER_COMMIT] = callbacks
        connection.info[SCOPE] = {}
        try:
            if workspace_id is not None:
                _name_workspace(connection, workspace_id)
                connection.info[WORKSPACE] = workspace_id
            yield connection
        finally:
            # `info` lives with the pooled connection; this transaction's hooks end with it.
            connection.info.pop(AFTER_COMMIT, None)
            connection.info.pop(SCOPE, None)
            connection.info.pop(WORKSPACE, None)
    for callback in callbacks:
        callback()


AFTER_COMMIT = "selecta.after_commit"
SCOPE = "selecta.transaction_scope"
WORKSPACE = "selecta.workspace"


def _name_workspace(connection: Connection, workspace_id: str) -> None:
    if is_postgres(connection):
        connection.execute(
            sa.text("SELECT set_config('app.workspace_id', :workspace, true)"),
            {"workspace": workspace_id},
        )


def named_workspace(connection: Connection) -> str | None:
    """The workspace `connection`'s transaction names for row-level security; None for a system
    transaction. Kept on both databases, so a SQLite test can ask what PostgreSQL would see."""
    return connection.info.get(WORKSPACE)


@contextlib.contextmanager
def workspace_scope(connection: Connection, workspace_id: str) -> Iterator[None]:
    """Name `workspace_id` for the statements inside, in a transaction that named none.

    A staff command runs as a system transaction, which most tenant tables let through. The
    tables whose policy has no system exception (`workspace_id = current_setting(...)`: the
    engine store, upload rights, storage-mode migrations, the seam cache) refuse every row until
    a workspace is named, so a system transaction that writes one of them for one account wraps
    that write in this. The name ends with the block, and an error inside rolls back what the
    block wrote. A transaction that already names another workspace is refused: a scope never
    moves from one workspace to another.
    """
    if not workspace_id:
        raise ValueError("workspace_id must be a workspace id, never empty")
    named = named_workspace(connection)
    if named == workspace_id:
        yield
        return
    if named is not None:
        raise ValueError("this transaction already names another workspace")
    with connection.begin_nested():
        _name_workspace(connection, workspace_id)
        connection.info[WORKSPACE] = workspace_id
        try:
            yield
        finally:
            connection.info.pop(WORKSPACE, None)
        # Only reached when the block succeeded; a rolled-back savepoint restores it itself.
        _name_workspace(connection, "")


def transaction_scope(connection: Connection) -> dict | None:
    """A dict that lives exactly as long as `connection`'s `transaction()`, for values that
    must not outlive it (uncommitted reads); None outside one."""
    return connection.info.get(SCOPE)


def after_commit(connection: Connection, callback: Callable[[], None]) -> bool:
    """Run `callback` after `connection`'s `transaction()` commits. False (and nothing is
    scheduled) when the connection isn't inside one."""
    callbacks = connection.info.get(AFTER_COMMIT)
    if callbacks is None:
        return False
    callbacks.append(callback)
    return True


def wall_clock() -> float:
    """This machine's clock in epoch seconds. SQLite's database time; tests replace it."""
    return time.time()


def db_now(connection: Connection) -> float:
    """The database's clock in epoch seconds. SQLite runs on this machine, so its clock is ours."""
    if is_postgres(connection):
        clock = sa.text("SELECT extract(epoch FROM clock_timestamp())")
        return float(connection.execute(clock).scalar_one())
    return wall_clock()


def lock_rows(select: Select) -> Select:
    """`FOR UPDATE SKIP LOCKED` where the database has row locks (see the module notes)."""
    return select.with_for_update(skip_locked=True)
