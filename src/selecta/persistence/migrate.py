"""Run and check schema migrations from code.

`upgrade(engine)` brings a database to the newest schema. The cloud runs it as a release step
before new code starts ("expand, deploy, contract"). The local app does not call it yet: it still
builds its original SQLite tables itself (backed up before each upgrade by `local_upgrade`), and
running these migrations on local files waits for those tables to move onto the shared schema
(docs/saas/06-data-model.md, 6.3).
`pending_changes(engine)` lists differences between the tables the code declares and the newest
migration, so CI can fail when someone changes a table without writing a migration.
`revision(message)` writes a new migration from those differences.
"""

from __future__ import annotations

from contextlib import contextmanager
import functools
import re
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine
from sqlalchemy.schema import CreateIndex

from selecta.persistence import metadata
from selecta.persistence.registry import include_object, load_all_tables

HERE = Path(__file__).parent / "migrations"


def _config(connection=None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(HERE))
    config.set_main_option("version_locations", str(HERE / "versions"))
    config.set_main_option("path_separator", "os")
    if connection is not None:
        config.attributes["connection"] = connection
    return config


@functools.cache
def _shipped() -> tuple[str | None, frozenset[str]]:
    """The newest migration this code ships and every one it ships, read from the files once.

    They can't change while the code runs. Reading them on every `/api/ready` cost 50 ms idle and
    6 s beside a mix being planned on another thread (each file read waits for the GIL), which
    made Render's 5 s health check fail and pull the API (2026-12-01)."""
    script = ScriptDirectory.from_config(_config())
    return script.get_current_head(), frozenset(rev.revision for rev in script.walk_revisions())


def head() -> str | None:
    """The newest migration the code knows about."""
    return _shipped()[0]


def current(engine: Engine) -> str | None:
    """The migration a database is at, or None before the first one."""
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def schema_state(engine: Engine) -> tuple[str, str | None]:
    """How this database stands against this code, and the migration it is at.

    "ready": at the code's newest migration. "ahead": at one this code doesn't ship, so a newer
    release migrated it; this code keeps serving, as "expand, deploy, contract" promises (a deploy
    runs its migrations before its new instances start, and an old instance that called itself
    not ready then was pulled by Render, leaving no instance at all until the new one was up).
    "behind": the code has migrations the database lacks, so it must not serve yet. One query."""
    applied = current(engine)
    newest, shipped = _shipped()
    if applied == newest:
        return "ready", applied
    return ("behind" if applied is None or applied in shipped else "ahead"), applied


@contextmanager
def _migration_connection(engine: Engine):
    """Open a migration transaction, suspending SQLite foreign-key checks around table rebuilds.

    Alembic's `batch_alter_table` on SQLite recreates tables via copy-and-drop; with
    `PRAGMA foreign_keys=ON`, dropping a parent table fails with `FOREIGN KEY constraint failed`
    whenever child rows reference it. SQLite ignores `PRAGMA foreign_keys` inside a transaction,
    so we toggle it on the raw DBAPI connection before `BEGIN` and restore it after commit/rollback.
    """
    if engine.dialect.name != "sqlite":
        with engine.begin() as connection:
            yield connection
        return
    with engine.connect() as connection:
        raw = connection.connection.dbapi_connection
        was_on = False
        if raw is not None:
            cursor = raw.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys")
                row = cursor.fetchone()
                was_on = bool(row and row[0])
                if was_on:
                    cursor.execute("PRAGMA foreign_keys=OFF")
            finally:
                cursor.close()
        try:
            with connection.begin():
                yield connection
        finally:
            if was_on and raw is not None:
                cursor = raw.cursor()
                try:
                    cursor.execute("PRAGMA foreign_keys=ON")
                finally:
                    cursor.close()


def upgrade(engine: Engine, target: str = "head") -> None:
    """Apply every migration up to `target`, in one transaction where the database allows."""
    with _migration_connection(engine) as connection:
        command.upgrade(_config(connection), target)


def downgrade(engine: Engine, target: str = "base") -> None:
    """Roll schema revisions back to `target`; callers must arrange their own data backup."""
    with _migration_connection(engine) as connection:
        command.downgrade(_config(connection), target)



def _sqlite_expression_index_changes(connection) -> list:
    """Audit indexes that SQLite cannot reflect for Alembic autogenerate.

    SQLite's SQLAlchemy inspector skips expression-based indexes entirely, so a
    clean compare_metadata() does not prove they survived the migration. Inspect
    the DDL in sqlite_master and compare it to the declared index SQL; the index
    name, uniqueness and expression must all match. Reflection warnings remain
    visible: they are a dialect limitation, not evidence of a missing index.
    """
    catalog = {
        (row["tbl_name"], row["name"]): row["sql"]
        for row in connection.exec_driver_sql(
            "SELECT tbl_name, name, sql FROM sqlite_master WHERE type = 'index'"
        ).mappings()
    }

    def definition(ddl: str) -> str:
        return re.sub(r"\s+", "", ddl.replace('"', "").replace("`", "")).lower()

    changes = []
    for table in metadata.tables.values():
        for index in table.indexes:
            if not any(not isinstance(expr, sa.Column) for expr in index.expressions):
                continue
            actual = catalog.get((table.name, index.name))
            if actual is None:
                changes.append(("missing_expression_index", table.name, index.name))
            else:
                expected = str(CreateIndex(index).compile(dialect=connection.dialect))
                if definition(actual) != definition(expected):
                    changes.append(("changed_expression_index", table.name, index.name))
    return changes

def pending_changes(engine: Engine) -> list:
    """What differs between the declared tables and this database (empty when they agree)."""
    load_all_tables()
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={"include_object": include_object, "compare_type": True},
        )
        changes = compare_metadata(context, metadata)
        if connection.dialect.name == "sqlite":
            changes.extend(_sqlite_expression_index_changes(connection))
        return changes


def revision(engine: Engine, message: str) -> None:
    """Write a new migration from the differences, against an up-to-date database."""
    with engine.begin() as connection:
        command.revision(_config(connection), message=message, autogenerate=True)
    _shipped.cache_clear()
