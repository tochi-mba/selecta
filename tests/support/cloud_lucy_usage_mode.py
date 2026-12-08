"""Helpers that test_cloud_lucy_usage_mode.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import pytest

from selecta import flags
from selecta.ai.usage_mode import WINDOWS_FLAG
from selecta.flags.matching import Rule, RuleKind, RuleSnapshot
from selecta.identity.schema import users, workspace_members, workspaces
from selecta.persistence import transaction

NOW = 1_800_000_000.0


BUILD = "+cloud.local_media +lucy.cloud_conversation"


WORKSPACE, OWNER, MEMBER = "ws-mode", "user-owner", "user-member"


NO_RULES = RuleSnapshot(1, {})


def grant(*workspace_ids: str) -> RuleSnapshot:
    rule = Rule(RuleKind.WORKSPACES, {"ids": list(workspace_ids), "on": True})
    return RuleSnapshot(1, {WINDOWS_FLAG: (rule,)})


@pytest.fixture(name="shadow_build")
def fixture_shadow_build():
    flags.use(f"{BUILD} +lucy.usage_shadow")
    yield
    flags.use(None)


@pytest.fixture(name="engine")
def fixture_engine(cloud_engine):
    """One workspace with its owner and a second member."""
    with transaction(cloud_engine) as conn:
        for user in (OWNER, MEMBER):
            conn.execute(users.insert().values(
                id=user, auth_subject=f"auth|{user}", email_verified=True, timezone="UTC",
                age_confirmed=True, created_at=NOW - 86_400,
            ))
        conn.execute(workspaces.insert().values(
            id=WORKSPACE, name="Mine", kind="personal", owner_user_id=OWNER,
            created_at=NOW - 86_400,
        ))
        for user, role in ((OWNER, "owner"), (MEMBER, "editor")):
            conn.execute(workspace_members.insert().values(
                workspace_id=WORKSPACE, user_id=user, role=role, created_at=NOW - 86_400,
            ))
    return cloud_engine
