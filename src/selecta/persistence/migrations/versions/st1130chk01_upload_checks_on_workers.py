"""Upload checks on workers and the harmonic sweep in the background.

Revision ID: st1130chk01
Revises: merge_1130_heads

- `upload_sessions.status` admits "checking": every byte arrived and a worker is checking the
  file (`storage.upload_check_worker`, `storage.upload_checks`). `upload_sessions` gains
  `refusal_code`, the stable code of a refused file, so a page that learns the outcome after the
  upload finished says it in its own words.
- `harmonic_sweep_due` (`engine_store.sweep_due_schema`, `cloud.harmonic_background`): the
  accounts whose measured songs changed since their last harmonic sweep. Tenant data with the
  ordinary forced workspace policy: a workspace's transaction sees its own row, the maintenance
  leader's system transaction sees them all. Every account is marked once here, so the first
  sweeps find the songs measured before this revision.

`COLUMNS` pins what this revision creates, so a column added to the module later must arrive in
its own migration.
"""

import sqlalchemy as sa
from alembic import op

from selecta.engine_store import sweep_due_schema as schema

revision = "st1130chk01"
down_revision = "merge_1130_heads"
branch_labels = None
depends_on = None

OLD_STATUSES = (
    "planned", "uploading", "completing", "completed", "accepted", "rejected", "aborted", "expired",
)
NEW_STATUSES = (*OLD_STATUSES[:4], "checking", *OLD_STATUSES[4:])
COLUMNS = {"harmonic_sweep_due": ("workspace_id", "due_at", "visited_at")}
POLICY = "workspace_isolation"
SCOPE = "coalesce(current_setting('app.workspace_id', true), '')"
RULE = f"({SCOPE} = '' OR workspace_id = {SCOPE})"


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def _tables():
    declared = {table.name: tuple(table.c.keys()) for table in schema.ALL_TABLES}
    if declared != COLUMNS:
        raise RuntimeError("The harmonic sweep schema changed; add a new migration")
    return schema.ALL_TABLES


def upgrade() -> None:
    with op.batch_alter_table("upload_sessions") as batch:
        batch.drop_constraint(op.f("ck_upload_sessions_status"), type_="check")
        batch.add_column(sa.Column("refusal_code", sa.String(32), nullable=True))
        batch.create_check_constraint(
            op.f("ck_upload_sessions_status"), _one_of("status", NEW_STATUSES)
        )
    bind = op.get_bind()
    for table in _tables():
        table.create(bind)
    if bind.dialect.name == "postgresql":
        for name in COLUMNS:
            op.execute(f'ALTER TABLE "{name}" ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE "{name}" FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY {POLICY} ON "{name}" USING {RULE} WITH CHECK {RULE}')
    # every account once: the songs measured before this revision are swept too
    op.execute(
        "INSERT INTO harmonic_sweep_due (workspace_id, due_at) "
        "SELECT id, 0 FROM workspaces"
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for name in COLUMNS:
            op.execute(f'DROP POLICY IF EXISTS {POLICY} ON "{name}"')
    for table in reversed(_tables()):
        table.drop(bind)
    # a file a worker was checking goes back to waiting for the API's own check
    op.execute("UPDATE upload_sessions SET status = 'completed' WHERE status = 'checking'")
    with op.batch_alter_table("upload_sessions") as batch:
        batch.drop_constraint(op.f("ck_upload_sessions_status"), type_="check")
        batch.create_check_constraint(
            op.f("ck_upload_sessions_status"), _one_of("status", OLD_STATUSES)
        )
        batch.drop_column("refusal_code")
