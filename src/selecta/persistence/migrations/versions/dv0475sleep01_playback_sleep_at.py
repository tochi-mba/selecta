"""A sleep timer on the playback session (ADR-0475 G2 64, T-20261125-f25b).

Revision ID: dv0475sleep01
Revises: lc0498act01

`playback_sessions.sleep_at` is the server time at which the music fades and pauses, set from any
device with `set_sleep` (flag `devices.sleep_timer`). Empty on every existing row: no timer. No
new table, so the workspace isolation policies are unchanged.
"""

import sqlalchemy as sa
from alembic import op

revision = "dv0475sleep01"
down_revision = "lc0498act01"
branch_labels = None
depends_on = None

SESSION_ZONE_INDEX = "uq_playback_sessions_workspace_id_zone"


def upgrade() -> None:
    with op.batch_alter_table("playback_sessions") as batch:
        batch.add_column(sa.Column("sleep_at", sa.Float(precision=53), nullable=True))


def downgrade() -> None:
    # SQLite's rebuild cannot see the expression index; take it off and put it back.
    op.drop_index(SESSION_ZONE_INDEX, table_name="playback_sessions")
    with op.batch_alter_table("playback_sessions") as batch:
        batch.drop_column("sleep_at")
    op.create_index(
        SESSION_ZONE_INDEX,
        "playback_sessions",
        ["workspace_id", sa.text("coalesce(zone_id, '')")],
        unique=True,
    )
