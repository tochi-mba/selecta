"""Each Alembic chain ends in one head (T-20261125-14a6).

Two sessions adding a migration to main at once each point theirs at the same parent, and the chain
forks: an upgrade to "head" then stops with "multiple heads". On 2026-11-25 main gained two room
migrations while the engine store added one, and the chain had to be re-pointed by hand. This says
so the moment it happens, naming the heads, instead of at the next upgrade.
"""

from __future__ import annotations

import pytest
from alembic.script import ScriptDirectory

from selecta.engine_store import library
from selecta.persistence import migrate

CHAINS = {
    "shared (persistence/migrations)": migrate._config,
    "library (engine_store/library_migrations)": library._config,
}


@pytest.mark.parametrize("chain", sorted(CHAINS))
def test_a_migration_chain_has_one_head(chain):
    heads = ScriptDirectory.from_config(CHAINS[chain]()).get_heads()
    assert len(heads) == 1, (
        f"the {chain} chain forks into heads {sorted(heads)}: point the newer migration's "
        "down_revision at the other head, or add a merge revision"
    )
