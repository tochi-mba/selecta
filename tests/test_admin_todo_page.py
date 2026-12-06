"""The console's read-only To-do page (admin.todo_page, T-20261124-6448): it lists the repo's
docs/todo items with their fields and words, filters them, and never writes."""

from __future__ import annotations

import pytest
from cloud_admin_kit import make_world

from selecta.admin import todo_list


@pytest.fixture
def world(cloud_engine, tmp_path, monkeypatch):
    items = tmp_path / "items"
    items.mkdir()
    for item_id, title, area, status, priority in (
            ("T-20261201-aaaa", "Fix the shelf", "library", "open", "later"),
            ("T-20261202-bbbb", "Ship the banner", "admin", "doing", "now"),
            ("T-20261203-cccc", "Old work", "admin", "done", "high")):
        (items / f"{item_id}-x.md").write_text(
            f"---\nid: {item_id}\ntitle: {title}\narea: {area}\nstatus: {status}\n"
            f"priority: {priority}\nwho: claude\ncreated: 2026-12-01\nsource: test\ncommit:\n"
            f"---\n\nWords about {title.lower()}.\n", encoding="utf-8")
    (items / "T-20261204-dddd-broken.md").write_text("no header\n", encoding="utf-8")
    monkeypatch.setattr(todo_list, "folder", lambda: items)
    todo_list.forget()
    built = make_world(cloud_engine, staff=("owner", "auditor"))
    yield built
    built.http.__exit__(None, None, None)
    todo_list.forget()


def test_the_page_lists_what_is_left_first_by_priority(world):
    answer = world.get("/api/admin/todo", "auditor")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["found"] is True
    assert [i["id"] for i in body["items"]] == ["T-20261202-bbbb", "T-20261201-aaaa"]
    assert body["counts"]["done"] == 1 and body["areas"] == ["admin", "library"]
    assert body["items"][0]["body"] == "Words about ship the banner."


def test_filters_and_search(world):
    done = world.get("/api/admin/todo", status="done").json()["items"]
    assert [i["title"] for i in done] == ["Old work"]
    assert [i["id"] for i in world.get("/api/admin/todo", area="library").json()["items"]] == [
        "T-20261201-aaaa"]
    assert [i["id"] for i in world.get("/api/admin/todo", q="BANNER").json()["items"]] == [
        "T-20261202-bbbb"]


def test_a_customer_is_refused(world):
    assert world.get("/api/admin/todo", "customer").status_code in (401, 403, 404)


def test_the_checkout_has_the_real_list():
    found = todo_list.folder()
    assert found is not None and any(found.glob("T-20261124-6448-*.md"))
