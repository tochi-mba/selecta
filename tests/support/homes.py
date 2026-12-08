"""A Desktop home of its own for each test: SELECTA_HOME points at it, and it is let go after."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from selecta import flags
from selecta.config import Settings
from selecta.engine_store import library


def desktop_home(tmp_path, monkeypatch) -> Iterator[Settings]:
    """An empty home under tmp_path; afterwards flags go back to their defaults and the
    library forgets its database."""
    monkeypatch.setenv("SELECTA_HOME", str(tmp_path / "home"))
    settings = Settings(tmp_path / "home")
    settings.home.mkdir(parents=True)
    yield settings
    flags.use(None)
    library.forget(settings.db_path)


@pytest.fixture(name="home")
def fixture_home(tmp_path, monkeypatch) -> Iterator[Settings]:
    yield from desktop_home(tmp_path, monkeypatch)


@pytest.fixture(name="home", autouse=True)
def fixture_home_for_every_test(tmp_path, monkeypatch) -> Iterator[Settings]:
    yield from desktop_home(tmp_path, monkeypatch)
