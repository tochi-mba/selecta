"""Cloud Lucy's default path: with no flag named, she writes plans (ADR-0490).

The owner decided on 2026-11-29 to switch `lucy.cloud_plans` on for every plan. Every other
Cloud Lucy test names its path (`lucy_cloud_paths`); this one names none, so it holds the
build's own default, and that one flag is the whole of the way back.
"""

from __future__ import annotations

import lucy_cloud_paths
import pytest
from cloud_party import CAROL
from support.lucy_cloud_plans import (
    LIBRARY,
    THREE_STEPS,
    _party,
    converse,
    plan,
    revisions,
    runs,
    script,
    send,
    songs,
)

from selecta import flags
from selecta.lucy import cloud_agent, cloud_tools, cloud_weft

pytest_plugins = ("cloud_party",)


@pytest.fixture
def default(party, monkeypatch):
    """Cloud Lucy with no word about the plan path either way: the build's own default."""
    yield _party(party, monkeypatch, lucy_cloud_paths.BUILD)
    cloud_agent.RUNNER.wait()
    flags.use(None)


def test_with_no_flag_named_a_turn_writes_plans_and_one_flag_goes_back(default):
    """`lucy.cloud_plans` is on by default (the owner's decision of 2026-11-29, ADR-0490), and
    `-lucy.cloud_plans` is the whole of the way back."""
    assert flags.registry()[cloud_weft.FLAG].default is True
    songs(default, CAROL, LIBRARY)
    provider = script(default, [plan(THREE_STEPS), {"chunks": ["Proposed."]}])
    send(default, CAROL, converse(default, CAROL), "Make a mix with Burna Boy")
    assert [tool["name"] for tool in provider.tools[0]] == ["selecta"]
    assert runs(default)[0]["tool_schema_version"].startswith(cloud_weft.VERSION_PREFIX)
    assert len(revisions(default, CAROL)) == 1

    flags.use(f"{lucy_cloud_paths.BUILD} -{cloud_weft.FLAG}")
    provider = script(default, [{"chunks": ["Hello."]}])
    send(default, CAROL, converse(default, CAROL), "hi")
    assert "search_songs" in [tool["name"] for tool in provider.tools[0]]
    assert runs(default)[-1]["tool_schema_version"] == cloud_tools.TOOL_SCHEMA_VERSION
