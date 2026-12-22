"""The try-out cards under tryout/ stay well formed, and scripts/tryout.py does what its help says.

The real folder is checked once; everything else runs on made-up cards in a temporary folder.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import todo  # noqa: E402

import tryout  # noqa: E402

NOW = dt.datetime(2026, 12, 22, 14, 30, tzinfo=dt.UTC)

CARD = """---
id: {id}
title: {title}
status: {status}
priority: {priority}
area: {area}
gear: [{gear}]
session: {session}
todos: [{todos}]
added: 2026-12-22
last_tested: ""
---

## Setup

- Open the app.

## Steps to try

1. Use the feature end to end.

## What good looks like

- It answers at once.

## Edge cases to poke

- Go offline in the middle.
"""


def card(
    cid: str,
    *,
    title: str = "Check a feature",
    status: str = "untested",
    priority: int = 2,
    area: str = "shell",
    gear: str = "laptop-only",
    session: str = "laptop-5min",
    todos: str = "",
) -> str:
    return CARD.format(
        id=cid,
        title=title,
        status=status,
        priority=priority,
        area=area,
        gear=gear,
        session=session,
        todos=todos,
    )


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    cards = tmp_path / "tryout"
    cards.mkdir()
    (cards / "STRATEGY.md").write_text("# Strategy\n\nNot a card.\n", encoding="utf-8")
    (cards / "alpha-smoke.md").write_text(
        card("alpha-smoke", title="Alpha smoke"), encoding="utf-8"
    )
    (cards / "beta-room.md").write_text(
        card(
            "beta-room",
            title="Beta room",
            priority=1,
            area="rooms",
            gear="guests",
            session="rooms-party",
        ),
        encoding="utf-8",
    )
    (cards / "gamma-phone.md").write_text(
        card(
            "gamma-phone",
            title="Gamma phone",
            status="needs-fix",
            priority=1,
            area="devices",
            gear="phone, guests",
            session="phones-and-devices",
        ),
        encoding="utf-8",
    )
    return tmp_path


@pytest.fixture
def run(folder: Path, capsys: pytest.CaptureFixture[str]):
    def call(*args: str) -> tuple[int, str, str]:
        code = tryout.main(["-C", str(folder), *args], now=NOW)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return call


def test_the_cards_in_the_repository_are_well_formed(capsys: pytest.CaptureFixture[str]) -> None:
    assert tryout.main(["-C", str(ROOT), "check"]) == 0, capsys.readouterr().err
    assert list((ROOT / "tryout").glob("*.md")), "tryout/ has no cards"


def test_a_cards_area_is_one_the_to_do_list_knows() -> None:
    assert tryout.AREAS == todo.AREAS
    assert tryout.TODO_FIELDS == todo.FIELDS
    assert set(tryout.TODO_PRIORITY.values()) <= set(todo.PRIORITIES)


def test_list_filters_by_status_gear_and_area(run) -> None:
    code, out, _ = run("list")
    assert code == 0 and all(name in out for name in ("alpha-smoke", "beta-room", "gamma-phone"))
    code, out, _ = run("list", "--status", "needs-fix")
    assert "gamma-phone" in out and "alpha-smoke" not in out
    code, out, _ = run("list", "--gear", "guests", "--json")
    assert [row["id"] for row in json.loads(out)] == ["gamma-phone", "beta-room"]
    code, out, _ = run("list", "--area", "billing")
    assert code == 0 and "no matching try-out cards" in out
    code, _, err = run("list", "--gear", "projector")
    assert code == 1 and "unknown gear" in err


def test_next_puts_needs_fix_first_and_keeps_to_the_filters(run) -> None:
    assert "id: gamma-phone" in run("next")[1]
    assert "id: alpha-smoke" in run("next", "--gear", "laptop-only")[1]
    code, out, _ = run("next", "--session", "business-venue")
    assert code == 1 and "nothing left to test" in out


def test_show_and_plan(run) -> None:
    assert "title: Beta room" in run("show", "beta-room")[1]
    code, _, err = run("show", "missing-card")
    assert code == 1 and "no try-out card" in err
    out = run("plan")[1]
    assert all(name in out for name in ("laptop-5min", "rooms-party", "phones-and-devices"))
    out = run("plan", "--gear", "phone")[1]
    assert "phones-and-devices" in out and "laptop-5min" not in out


def test_add_pass_skip_and_reset(run, folder: Path) -> None:
    added = (
        "add",
        "delta-ear",
        "--title",
        "Delta by ear",
        "--area",
        "local-app",
        "--gear",
        "headphones,laptop-only",
        "--session",
        "desktop-listening",
        "--priority",
        "1",
    )
    assert run(*added)[0] == 0
    assert run("check")[0] == 0
    code, _, err = run(*added)
    assert code == 1 and "already exists" in err
    code, _, err = run(
        "add",
        "epsilon",
        "--title",
        "No such area",
        "--area",
        "audio",
        "--gear",
        "phone",
        "--session",
        "rooms-party",
    )
    assert code == 1 and "area must be one of" in err

    assert run("pass", "delta-ear", "--note", "No clicks at the joins")[0] == 0
    text = (folder / "tryout" / "delta-ear.md").read_text(encoding="utf-8")
    assert "status: passed" in text and "last_tested: 2026-12-22" in text
    assert "2026-12-22 14:30Z: PASSED - No clicks at the joins" in text

    assert run("skip", "beta-room", "--note", "Nobody round tonight")[0] == 0
    assert "status: skipped" in (folder / "tryout" / "beta-room.md").read_text(encoding="utf-8")
    assert run("reset", "beta-room")[0] == 0
    text = (folder / "tryout" / "beta-room.md").read_text(encoding="utf-8")
    assert "status: untested" in text and 'last_tested: ""' in text
    assert "SKIPPED - Nobody round tonight" in text, "the log of what was tried is kept"


def test_a_failed_card_opens_one_to_do_in_the_lists_own_format(run, folder: Path) -> None:
    code, _, err = run("fail", "alpha-smoke", "--note", " ")
    assert code == 1 and "--note cannot be empty" in err

    code, out, _ = run("fail", "alpha-smoke", "--note", "Focus ring sticks", "--make-todo")
    assert code == 0 and "opened: to-do T-20261222-" in out
    [item] = (folder / "docs" / "todo" / "items").glob("*.md")
    assert todo.problems(item) == []
    fields, body = todo.parse(item)
    assert fields["title"] == "Fix: Alpha smoke" and fields["source"] == "tryout/alpha-smoke.md"
    assert (fields["area"], fields["status"], fields["priority"]) == ("shell", "open", "normal")
    assert "Focus ring sticks" in body
    text = (folder / "tryout" / "alpha-smoke.md").read_text(encoding="utf-8")
    assert "status: needs-fix" in text and f"todos: [{fields['id']}]" in text
    assert run("check")[0] == 0

    later = dt.datetime(2026, 12, 23, 9, 0, tzinfo=dt.UTC)
    assert (
        tryout.main(
            ["-C", str(folder), "fail", "alpha-smoke", "--note", "Still there", "--make-todo"],
            now=later,
        )
        == 0
    )
    assert len(list((folder / "docs" / "todo" / "items").glob("*.md"))) == 1

    item.write_text(
        item.read_text(encoding="utf-8").replace("status: open", "status: done"), encoding="utf-8"
    )
    assert (
        tryout.main(
            ["-C", str(folder), "fail", "alpha-smoke", "--note", "Back again", "--make-todo"],
            now=later,
        )
        == 0
    )
    assert len(list((folder / "docs" / "todo" / "items").glob("*.md"))) == 2


@pytest.mark.parametrize(
    "name, text, complaint",
    [
        ("bad-ascii", card("bad-ascii", title="Has an em\u2014dash"), "ASCII"),
        ("wrong-name", card("other-name"), "does not match filename"),
        (
            "empty-part",
            card("empty-part").replace("- Go offline in the middle.", ""),
            "Edge cases to poke",
        ),
        ("too-long", card("too-long") + "\n- More\n" * 550, "1000 lines"),
        ("bad-gear", card("bad-gear", gear="projector"), "unknown gear"),
        ("bad-session", card("bad-session", session="audio-rig"), "unknown session"),
        ("bad-todo", card("bad-todo", todos="fix-me"), "to-do ids like"),
        ("lost-todo", card("lost-todo", todos="T-20261222-abcd"), "is not on the to-do list"),
    ],
)
def test_check_refuses_a_malformed_card(
    run, folder: Path, name: str, text: str, complaint: str
) -> None:
    assert run("check")[0] == 0
    (folder / "tryout" / f"{name}.md").write_text(text, encoding="utf-8")
    code, _, err = run("check")
    assert code == 1 and complaint in err


def test_export_html_writes_one_page_that_sets_text_only(run, folder: Path) -> None:
    page = folder / "out" / "tryouts.html"
    assert run("export-html", str(page))[0] == 0
    html = page.read_text(encoding="utf-8")
    assert all(name in html for name in ("alpha-smoke", "beta-room", "gamma-phone", "session-bar"))
    assert "innerHTML" not in html
