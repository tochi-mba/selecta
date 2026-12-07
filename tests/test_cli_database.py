"""`selecta db upgrade` with nothing to migrate stops after one read (T-20261201-dc25).

It is every Cloud release's pre-deploy step and the deploy waits on it; each step it takes is
printed with the seconds since it started, so a slow one shows what it waited on.
"""

from __future__ import annotations

from typer.testing import CliRunner

from selecta import cli_database
from selecta.persistence import migrate


class _Engine:
    disposed = False

    def dispose(self) -> None:
        self.disposed = True


def _run(monkeypatch, at: str | None):
    engine, upgraded = _Engine(), []
    monkeypatch.setattr(cli_database, "cloud_database_engine", lambda: engine)
    monkeypatch.setattr(migrate, "head", lambda: "rev-new")
    monkeypatch.setattr(migrate, "current", lambda _engine: at)
    monkeypatch.setattr(migrate, "upgrade", lambda _engine: upgraded.append(True))
    result = CliRunner().invoke(cli_database.database_app, ["upgrade"])
    return result, upgraded, engine


def test_nothing_to_migrate_reads_the_revision_and_stops(monkeypatch):
    result, upgraded, engine = _run(monkeypatch, "rev-new")
    assert result.exit_code == 0, result.output
    assert upgraded == [] and engine.disposed
    assert "rev-new is current; nothing to migrate" in result.output
    assert "s] Connecting to the Cloud database" in result.output


def test_a_database_behind_is_migrated(monkeypatch):
    result, upgraded, engine = _run(monkeypatch, "rev-old")
    assert result.exit_code == 0, result.output
    assert upgraded == [True] and engine.disposed
    assert "s] Migrating to rev-new" in result.output and "rev-old → rev-new" in result.output


def test_the_selecta_command_still_has_the_db_commands():
    from selecta import cli

    names = {command.name for command in cli.database_app.registered_commands}
    assert names == {"upgrade", "current"}
