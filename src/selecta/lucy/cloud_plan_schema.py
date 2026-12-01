"""Cloud Lucy's kept plans and staff traces (ADR-0490 phase 5, LR-0490-09).

- `lucy_cloud_plans`: each plan a turn ran, as WeftAI's plan store keeps it (its steps as
  written and how each ended), plus the ids of the songs its seeded names held. A card's
  filter edit reruns it with no model (`cloud_plans.rerun`). It lives in the person's own
  workspace beside their conversation, under the same row-level security.
- `lucy_cloud_traces`: one row per plan for staff, from `weftai.build_trace`, with nothing a
  person wrote and no song title in it (`cloud_trace.scrub`): operation names, statuses, step
  order, the shape of each step's input, counts, timings, the model and what it cost.

Both lead with `workspace_id` and get the forced workspace isolation policy in their migration
(`lc0495pln01`). The migration checks this list, so a schema change needs a new migration.
"""

from __future__ import annotations

import sqlalchemy as sa

from selecta.persistence import Epoch, Id, metadata

lucy_cloud_plans = sa.Table(
    "lucy_cloud_plans",
    metadata,
    sa.Column("workspace_id", Id, nullable=False),
    sa.Column("id", Id, nullable=False),
    sa.Column("conversation_id", Id, nullable=False),
    sa.Column("turn_id", Id, nullable=False),
    sa.Column("steps", sa.JSON, nullable=False),
    sa.Column("outcome", sa.JSON, nullable=False),
    # names the plan read that were not its own steps: {name: {"type": ..., "ids": [...]}}
    sa.Column("seeds", sa.JSON, nullable=False),
    sa.Column("created_at", Epoch, nullable=False),
    sa.PrimaryKeyConstraint("workspace_id", "id"),
    sa.Index("ix_lucy_cloud_plans_conversation", "workspace_id", "conversation_id",
             "created_at"),
)

lucy_cloud_traces = sa.Table(
    "lucy_cloud_traces",
    metadata,
    sa.Column("workspace_id", Id, nullable=False),
    sa.Column("id", Id, nullable=False),
    sa.Column("turn_id", Id, nullable=False),
    sa.Column("run_id", Id, nullable=True),
    sa.Column("plan_id", Id, nullable=True),
    # "plan" (a model wrote it), "builtin" (no model) or "rerun" (a card's filter edit)
    sa.Column("kind", sa.String(16), nullable=False),
    sa.Column("deployment", sa.String(64), nullable=True),
    sa.Column("tier", sa.String(16), nullable=True),
    sa.Column("request_class", sa.String(24), nullable=True),
    sa.Column("slice", sa.String(24), nullable=False, server_default=""),
    sa.Column("ok", sa.Boolean, nullable=False),
    sa.Column("duration_ms", sa.Integer, nullable=False),
    sa.Column("tokens_in", sa.Integer, nullable=False, server_default="0"),
    sa.Column("tokens_out", sa.Integer, nullable=False, server_default="0"),
    sa.Column("cost_usd", sa.Float, nullable=False, server_default="0"),
    sa.Column("steps", sa.JSON, nullable=False),
    sa.Column("issues", sa.JSON, nullable=False),
    sa.Column("created_at", Epoch, nullable=False),
    sa.PrimaryKeyConstraint("workspace_id", "id"),
    sa.Index("ix_lucy_cloud_traces_turn", "turn_id", "created_at"),
    sa.Index("ix_lucy_cloud_traces_age", "workspace_id", "created_at"),
)

ALL_TABLES = [lucy_cloud_plans, lucy_cloud_traces]

__all__ = ["ALL_TABLES", "lucy_cloud_plans", "lucy_cloud_traces"]
