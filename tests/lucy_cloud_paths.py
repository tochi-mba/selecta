"""Which of Cloud Lucy's two paths a test runs on (ADR-0490).

Cloud Lucy writes plans by default (`lucy.cloud_plans`): the model is given one tool and writes
a plan of steps. With the flag off she calls her six older plain tools one at a time. That older
path is the way back for one release, and while it exists these tests hold it to what it was.

Every test file that runs a Cloud Lucy turn takes its flags from here, so the path is named in
one place and never left to the build's default:

- `cloud_path` is the fixture a file's own `lucy` fixture asks for. It says which path the test
  is on. Left alone, that is the plain tools.
- `both_paths_except(PLAIN_ONLY)` is a test module's `pytest_generate_tests`. Every test of the
  module that reaches `cloud_path` then runs twice, once on each path, except the ones named in
  `PLAIN_ONLY`, each with the reason it is about the plain tools only. A new test in such a
  module runs on both paths without being asked to.
- `use(extra)` sets the flags, on the path the test is running on. A `lucy` fixture calls it
  once the app exists; a test that changes another flag part way calls it again.
- `search`, `propose_all` and `either` write a scripted model call, or pick the words to
  expect, for the path the test is on, so a test about something both paths share (what a
  message costs, saving a proposal, the words at a limit) needs no copy of itself.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import pytest

from selecta import flags

FLAG = "lucy.cloud_plans"
BUILD = "+cloud.local_media +lucy.cloud_conversation"
"""The two flags every Cloud Lucy test turns on."""
PLAIN, PLANS = "plain-tools", "plans"
"""The rollback path and the default path, as a test's id names them."""
PLAN_TOOL = "selecta"
"""The one tool of the plan path (`cloud_weft.TOOL_NAME`)."""
_SIGN = {PLAIN: "-", PLANS: "+"}
_now = {"path": PLAIN}


def on_plans() -> bool:
    return _now["path"] == PLANS


def flag_text(extra: str = "", path: str | None = None) -> str:
    """`SELECTA_FLAGS` text for Cloud Lucy on a path (the running test's unless one is named),
    with `extra` flags after it."""
    chosen = _now["path"] if path is None else path
    return f"{BUILD} {_SIGN[chosen]}{FLAG} {extra}".strip()


def use(extra: str = "", path: str | None = None) -> None:
    """Set this process's flags for Cloud Lucy on the running test's path."""
    flags.use(flag_text(extra, path))


@pytest.fixture
def cloud_path(request) -> Any:
    """The path this test's Cloud Lucy turns run on.

    Left alone it is the plain tools: `lucy.cloud_plans` named off, which is the rollback path.
    The tests that use it that way cover the rollback path until it is deleted (to-do
    T-20261129-91b0, ADR-0490 task 14), and go with it. A module that sets
    `pytest_generate_tests = both_paths_except(...)` runs its tests on the plan path as well,
    which is the path every account is on by default.

    The fixture only says which path; the file's own `lucy` fixture calls `use()` once the
    app is made, as it always set its flags."""
    _now["path"] = getattr(request, "param", PLAIN)
    yield _now["path"]
    _now["path"] = PLAIN
    flags.use(None)


def both_paths_except(plain_only: Mapping[str, str] | None = None) -> Callable[[Any], None]:
    """A module's `pytest_generate_tests`: run each of its tests that reaches `cloud_path` on
    both paths, except those named in `plain_only` (test name to why it is about the plain
    tools only: usually that it scripts one of the six plain tools by name)."""
    left = dict(plain_only or {})

    def pytest_generate_tests(metafunc: Any) -> None:
        gone = sorted(name for name in left if not hasattr(metafunc.module, name))
        if gone:
            # a renamed test would otherwise start running on both paths, or a stale name sit
            raise pytest.UsageError(
                f"{metafunc.module.__name__}.PLAIN_ONLY names tests that are not there: {gone}")
        if "cloud_path" not in metafunc.fixturenames:
            return
        if metafunc.function.__name__ in left:
            return
        metafunc.parametrize("cloud_path", [PLAIN, PLANS], indirect=True)

    return pytest_generate_tests


# A scripted model call, written for the path the test is on --------------------------------


def search(query: str, **more: Any) -> dict:
    """One scripted model step that searches the library for `query`: the plain tool, or a plan
    of one step. `more` is the rest of the step (chunks, tokens)."""
    if on_plans():
        call = {"name": PLAN_TOOL, "input": {"steps": [
            {"id": "found", "op": "tracks.search", "input": {"text": query}}]}}
    else:
        call = {"name": "search_songs", "input": {"query": query}}
    return {"calls": [call], **more}


def propose_all_call(name: str, song_ids: list[int], summary: str = "x") -> dict:
    """One model call that proposes a new mix of the whole library: the plain tool with every
    id, or a plan that reads the library and proposes what it holds. For a test whose library
    is exactly the songs it wants in the mix; the two paths may order them differently."""
    if on_plans():
        return {"name": PLAN_TOOL, "input": {"steps": [
            {"id": "all", "op": "tracks.search", "input": {}},
            {"id": "made", "op": "proposals.new",
             "input": {"from": "$all", "name": name, "summary": summary}}]}}
    return {"name": "propose_new_mix",
            "input": {"name": name, "song_ids": list(song_ids), "summary": summary}}


def propose_all(name: str, song_ids: list[int], summary: str = "x", **more: Any) -> dict:
    """`propose_all_call` as one scripted model step."""
    return {"calls": [propose_all_call(name, song_ids, summary)], **more}


def either(*, plain: Any, plans: Any) -> Any:
    """What to expect on the path the test is on, where the two paths say a thing differently
    (the built-in answer names a song as "title - artist" on the plain tools and
    "artist - title" on the plan path)."""
    return plans if on_plans() else plain


__all__ = ["BUILD", "FLAG", "PLAIN", "PLANS", "PLAN_TOOL", "both_paths_except", "cloud_path",
           "either", "flag_text", "on_plans", "propose_all", "propose_all_call", "search",
           "use"]
