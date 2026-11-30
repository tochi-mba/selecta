"""Which accounts the background harmonic sweep should visit (`cloud.harmonic_background`).

- `harmonic_sweep_due`: one row per workspace whose measured songs changed since its last sweep
  finished. Saving a song's facts marks it (`engine_store.facts_store.save`, in the same write);
  the maintenance leader's `harmonic_sweep` task (`engine_store.harmonic_background`) visits the
  marked workspaces in turn, a bounded slice each, and removes a mark once nothing is left to
  compare and no newer mark came in meanwhile. `due_at` is when it was last marked, `visited_at`
  when the task last gave it a slice (accounts not visited yet go first, then the longest
  waiting).

The engine store's own tables are fail-closed (a transaction that names no workspace sees none of
their rows), so the leader could not find the accounts with work by looking at them. This table
gets the ordinary workspace policy instead (migration st1130chk01): a workspace's transaction sees
only its own row, and the leader's system transaction sees every row. It holds no song, no name
and no person: only that an account has songs to compare. Account deletion removes it with every
other workspace row.
"""

from __future__ import annotations

import sqlalchemy as sa

from selecta.persistence import Epoch, Id, metadata

harmonic_sweep_due = sa.Table(
    "harmonic_sweep_due",
    metadata,
    sa.Column("workspace_id", Id, primary_key=True),
    sa.Column("due_at", Epoch, nullable=False),
    sa.Column("visited_at", Epoch, nullable=True),
)

ALL_TABLES = (harmonic_sweep_due,)

__all__ = ["ALL_TABLES", "harmonic_sweep_due"]
