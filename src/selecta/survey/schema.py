"""The must-have survey's table: one row per workspace and member.

A row is made the first time the member answers or says "Not now", so a member who was never
asked has none. It holds the answer to the first question (`feeling`), the three answers in the
member's own words, the plan they were on when they answered (so the tally can be read by plan
without joining billing history), and how often they said "Not now".

`status` is where the member stands:

- `dismissed`: they said "Not now" (`dismissals` times, last at `last_dismissed_at`);
- `answered`: their answers are here;
- `expired`: they answered, and the answers were removed when their keeping time ran out
  (`must_have.RETENTION_S`). The row stays so they are never asked again.

Tenant data: the migration gives the table the forced workspace policy, and the primary key
starts with `workspace_id`.
"""

from __future__ import annotations

import sqlalchemy as sa

from selecta.persistence import Epoch, Id, metadata

FEELINGS = ("very_disappointed", "somewhat_disappointed", "not_disappointed", "no_longer_use")
STATUSES = ("dismissed", "answered", "expired")
# The most a member may write for one question, in characters.
MAX_TEXT = 1000


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


must_have_survey = sa.Table(
    "must_have_survey",
    metadata,
    sa.Column("workspace_id", Id, primary_key=True),
    sa.Column("user_id", Id, primary_key=True),
    sa.Column("status", sa.String(12), nullable=False),
    sa.Column("dismissals", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("last_dismissed_at", Epoch, nullable=True),
    sa.Column("feeling", sa.String(24), nullable=True),
    sa.Column("who_benefits", sa.String(MAX_TEXT), nullable=True),
    sa.Column("main_benefit", sa.String(MAX_TEXT), nullable=True),
    sa.Column("improve", sa.String(MAX_TEXT), nullable=True),
    # The plan the member was on when they answered.
    sa.Column("plan_id", sa.String(32), nullable=True),
    sa.Column("answered_at", Epoch, nullable=True),
    sa.Column("created_at", Epoch, nullable=False),
    sa.Column("updated_at", Epoch, nullable=False),
    sa.CheckConstraint(_one_of("status", STATUSES), name="status"),
    sa.CheckConstraint("feeling IS NULL OR " + _one_of("feeling", FEELINGS), name="feeling"),
    sa.CheckConstraint(
        "status <> 'answered' OR (feeling IS NOT NULL AND answered_at IS NOT NULL)",
        name="answered_has_answer",
    ),
    sa.CheckConstraint("dismissals >= 0", name="dismissals"),
    # The tally reads every workspace's answers by status and feeling; deletion finds a person's
    # rows in workspaces they do not own.
    sa.Index("ix_must_have_survey_status_feeling", "status", "feeling"),
    sa.Index("ix_must_have_survey_user_id", "user_id"),
)

ALL_TABLES = [must_have_survey]

__all__ = ["ALL_TABLES", "FEELINGS", "MAX_TEXT", "STATUSES", "must_have_survey"]
