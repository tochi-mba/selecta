"""The Desktop API under test, on a home of the test's own."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from selecta.api import create_app
from selecta.config import Settings


def desktop_client(settings: Settings, web_dir: Path | None = None, *,
                   headers: dict[str, str] | None = None, **options) -> TestClient:
    """A client for `create_app(settings, ...)`. With no `web_dir` the site is a folder that
    does not exist (`<home>/no-web`), so only the API answers."""
    app = create_app(settings, web_dir or settings.home / "no-web", **options)
    return TestClient(app, headers=headers)
