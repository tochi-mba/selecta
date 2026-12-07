"""Fixed waits may only become fewer.

A test that sleeps a set time is slow when the thing is quick and flaky when it is slow; a test
should wait on the condition it means. Some waits are the point (nothing may happen for six
seconds; a measured frame rate), so this does not ban them: it counts them, and the count may only
fall. When you turn a fixed wait into a wait on a condition, lower the ceiling here too.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BROWSER = ("web/e2e", "web/e2e-cloud", "web/e2e-business")
CEILINGS = {"waitForTimeout": 167, "time.sleep": 59}


def _count(folders: tuple[str, ...], suffixes: tuple[str, ...], pattern: str) -> int:
    found = 0
    for folder in folders:
        for path in (ROOT / folder).rglob("*"):
            if path.suffix in suffixes:
                found += len(re.findall(pattern, path.read_text(encoding="utf-8")))
    return found


def test_browser_fixed_waits_only_fall() -> None:
    now = _count(BROWSER, (".ts",), r"\bwaitForTimeout\(")
    assert now <= CEILINGS["waitForTimeout"], "wait on a condition, not a fixed time"


def test_pytest_fixed_waits_only_fall() -> None:
    # a sleep inside a string (a child process told to hang) counts too; it is rare
    now = _count(("tests",), (".py",), r"\btime\.sleep\(")
    assert now <= CEILINGS["time.sleep"], "wait on a condition, not a fixed time"
