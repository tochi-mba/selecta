"""The repo's to-do list, read only, on the console's To-do page (T-20261124-6448).

The list is one Markdown file per item under `docs/todo/items/` (scripts/todo.py writes them).
The console only reads it: adding, closing and editing items stays in the repo, so the page and
the repo can never disagree. Where the files are:

- a checkout (local, the dev stack, tests): `docs/todo/items` at the repo root, found from this
  file's own place;
- the service image: `/app/docs/todo/items`, which infra/docker/service.Dockerfile copies in,
  found from the working directory (`WORKDIR /app`).

So the page shows the list as it was when the running build was made. The files are read at most
once a minute. Behind `admin.todo_page` (off: the page and its route are gone).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from sqlalchemy.engine import Connection

from selecta.authz.check import Actor, authorize

FLAG = "admin.todo_page"
STATUSES = ("open", "doing", "blocked", "done", "dropped")
PRIORITIES = ("now", "high", "normal", "later")
BODY_MAX = 6000
CACHE_S = 60.0
_cache: dict[str, Any] = {"at": -1e18, "folder": None, "items": []}


def folder() -> Path | None:
    """The items folder of this build: the checkout's, else the service image's."""
    for candidate in (Path(__file__).resolve().parents[3] / "docs" / "todo" / "items",
                      Path.cwd() / "docs" / "todo" / "items"):
        if candidate.is_dir():
            return candidate
    return None


def _parse(path: Path) -> dict[str, Any] | None:
    """One item's fields and body; a file that doesn't parse is left out, not fatal."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        end = lines.index("---", 1) if lines and lines[0].strip() == "---" else -1
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if end < 0:
        return None
    fields: dict[str, str] = {}
    for line in lines[1:end]:
        key, colon, value = line.partition(":")
        if colon:
            fields[key.strip()] = value.strip()
    if not fields.get("id") or not fields.get("title"):
        return None
    body = "\n".join(lines[end + 1:]).strip()
    return {"id": fields["id"], "title": fields["title"], "area": fields.get("area", ""),
            "status": fields.get("status", ""), "priority": fields.get("priority", ""),
            "who": fields.get("who", ""), "created": fields.get("created", ""),
            "source": fields.get("source", ""), "commit": fields.get("commit", ""),
            "body": body[:BODY_MAX], "cut": len(body) > BODY_MAX}


def _items() -> tuple[Path | None, list[dict[str, Any]]]:
    clock = time.monotonic()
    if clock - _cache["at"] > CACHE_S:
        found = folder()
        rows = [] if found is None else [
            row for row in (_parse(path) for path in sorted(found.glob("T-*.md"))) if row]
        rank = {name: place for place, name in enumerate(PRIORITIES)}
        rows.sort(key=lambda r: (rank.get(r["priority"], len(rank)), r["created"], r["id"]))
        _cache.update(at=clock, folder=found, items=rows)
    return _cache["folder"], _cache["items"]


def forget() -> None:
    _cache.update(at=-1e18, folder=None, items=[])


def todo(conn: Connection, actor: Actor, *, status: str = "", area: str = "", who: str = "",
         q: str = "") -> dict[str, Any]:
    """The items matching the filters, the counts by status, and the areas there are.

    `status` is one status, or empty for every item not done or dropped."""
    authorize(conn, actor, "platform.dashboard.read")
    where, rows = _items()
    counts = {name: sum(1 for r in rows if r["status"] == name) for name in STATUSES}
    areas = sorted({r["area"] for r in rows if r["area"]})
    words = q.strip().lower()
    shown = [
        r for r in rows
        if (r["status"] == status if status else r["status"] not in ("done", "dropped"))
        and (not area or r["area"] == area) and (not who or r["who"] == who)
        and (not words or words in f"{r['id']} {r['title']} {r['body']}".lower())]
    return {"found": where is not None, "items": shown[:500], "total": len(shown),
            "counts": counts, "areas": areas}


__all__ = ["FLAG", "folder", "forget", "todo"]
