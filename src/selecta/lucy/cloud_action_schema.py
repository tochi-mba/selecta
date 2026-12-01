"""Cloud Lucy's one-click actions (`cloud_actions`, flag `lucy.actions`).

`lucy_cloud_actions` holds one row per change Lucy asked the person to make: the WeftAI approval
request a plan step made when it waited for them (ADR-0016), and what became of it. The row's id
is the approval request's id, which is the id the page's card and its routes use.

- `kind` is the operation (`mix.apply`, `songs.favourite` ...), `target` what it changes, so a
  newer action of the same kind and target replaces an older one still waiting.
- `resume` is what the accept route needs to run the step in another process: the step as it
  was written, the approval request, and the songs each of its `$name` references held, as the
  approval request recorded them (`cloud_actions.resume_record`).
- `base` is what the change was made against (for a mix, the order the page sends as
  `x-mix-order`); the operation refuses as stale when the thing has changed since.
- `result` and `undo` say what accepting did and how to take it back; `accept_key` and
  `undo_key` are the person's idempotency keys, so the same press twice answers the same.

It leads with `workspace_id` and gets the forced workspace isolation policy in its migration
(`lc0498act01`), like every `lucy_cloud_*` table. The migration checks this list, so a schema
change needs a new migration.
"""

from __future__ import annotations

import sqlalchemy as sa

from selecta.persistence import Epoch, Id, metadata

lucy_cloud_actions = sa.Table(
    "lucy_cloud_actions",
    metadata,
    sa.Column("workspace_id", Id, nullable=False),
    # the WeftAI approval request's id (32 hex characters)
    sa.Column("id", sa.String(64), nullable=False),
    sa.Column("plan_id", Id, nullable=True),
    sa.Column("conversation_id", Id, nullable=False),
    sa.Column("turn_id", Id, nullable=True),
    sa.Column("user_id", Id, nullable=False),
    sa.Column("kind", sa.String(40), nullable=False),
    sa.Column("target", sa.String(200), nullable=False, server_default=""),
    # pending, applying, applied, declined, stale, replaced, failed, undone
    sa.Column("status", sa.String(16), nullable=False),
    sa.Column("title", sa.String(200), nullable=False),
    sa.Column("summary", sa.String(600), nullable=False, server_default=""),
    sa.Column("preview", sa.JSON, nullable=True),
    sa.Column("options", sa.JSON, nullable=False),
    sa.Column("base", sa.Text, nullable=True),
    sa.Column("resume", sa.JSON, nullable=False),
    sa.Column("result", sa.JSON, nullable=True),
    sa.Column("undo", sa.JSON, nullable=True),
    sa.Column("error", sa.String(400), nullable=True),
    sa.Column("run_on_page", sa.JSON, nullable=True),
    sa.Column("accept_key", sa.String(64), nullable=True),
    sa.Column("undo_key", sa.String(64), nullable=True),
    sa.Column("created_at", Epoch, nullable=False),
    sa.Column("updated_at", Epoch, nullable=False),
    sa.PrimaryKeyConstraint("workspace_id", "id"),
    sa.Index("ix_lucy_cloud_actions_conversation", "workspace_id", "conversation_id",
             "created_at"),
    sa.Index("ix_lucy_cloud_actions_waiting", "workspace_id", "kind", "target", "status"),
)

ALL_TABLES = [lucy_cloud_actions]

__all__ = ["ALL_TABLES", "lucy_cloud_actions"]
