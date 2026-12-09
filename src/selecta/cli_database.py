"""`selecta db`: the Cloud database's schema (moved out of `cli.py`, which is at its size).

`selecta db upgrade` is every Cloud release's pre-deploy step, and the whole deploy waits on it.
With nothing to migrate it reads the database's revision and stops, without starting Alembic's
migration environment, and every step says when it started, so a slow one shows what it waited
on (a release's step once took minutes with nothing to migrate).
"""

from __future__ import annotations

import os
import time

import typer
from rich.console import Console

from selecta.persistence import make_engine

database_app = typer.Typer(no_args_is_help=True, add_completion=False)
console = Console()


def cloud_database_engine():
    """Cloud database commands must never fall back to the user's local music database."""
    url = os.environ.get("SELECTA_DATABASE_URL", "").strip()
    if not url.startswith(("postgresql://", "postgresql+psycopg://")):
        raise typer.BadParameter(
            "Set SELECTA_DATABASE_URL to the Cloud PostgreSQL database; local SQLite is not "
            "upgraded by this command."
        )
    return make_engine(url)


def _step(started: float, what: str) -> None:
    console.print(f"[{time.monotonic() - started:6.1f} s] {what}", highlight=False)


@database_app.command("upgrade")
def database_upgrade() -> None:
    """Apply the checked-in Alembic migrations to the configured Cloud PostgreSQL database."""
    from selecta.persistence.migrate import current, head, upgrade

    started = time.monotonic()
    _step(started, "Reading the migrations this release ships")
    newest = head()
    _step(started, "Connecting to the Cloud database")
    engine = cloud_database_engine()
    try:
        before = current(engine)
        _step(started, f"Connected: the database is at {before or 'empty'}")
        if before == newest:
            console.print(f"Cloud database schema: {before} is current; nothing to migrate.")
            return
        _step(started, f"Migrating to {newest}")
        upgrade(engine)
        _step(started, "Migrated")
        console.print(f"Cloud database schema: {before or 'empty'} → {newest}.")
    finally:
        engine.dispose()


@database_app.command("current")
def database_current() -> None:
    """Show the configured Cloud database revision and the revision expected by this checkout."""
    from selecta.persistence.migrate import current, head

    engine = cloud_database_engine()
    try:
        console.print(f"Database: {current(engine) or 'empty'}; code: {head() or 'empty'}.")
    finally:
        engine.dispose()


@database_app.command("clean-titles")
def database_clean_titles(
    apply: bool = typer.Option(False, "--apply", help="Write the clean names; else only count."),
    show: int = typer.Option(10, help="How many example changes to print."),
) -> None:
    """Count, then with --apply clean, stored song titles and artists (`library.clean_titles`)."""
    from selecta.storage.catalogue_link import clean_titles_on
    from selecta.storage.clean_titles_repair import plan, repair

    if not clean_titles_on():
        console.print("library.clean_titles is off: nothing to clean.")
        raise typer.Exit(1)
    engine = cloud_database_engine()
    try:
        with engine.begin() as conn:
            changes = plan(conn)
            console.print(f"{len(changes)} songs would be renamed.", highlight=False)
            for change in changes[:show]:
                console.print(f"  {change.artist[0]} - {change.title[0]}  ->  "
                              f"{change.artist[1]} - {change.title[1]}",
                              highlight=False, markup=False)
            if not apply:
                console.print("Dry run: nothing written. Run again with --apply to write them.")
                return
            console.print(f"Renamed {repair(conn, changes)} songs.")
    finally:
        engine.dispose()


__all__ = ["cloud_database_engine", "database_app"]
