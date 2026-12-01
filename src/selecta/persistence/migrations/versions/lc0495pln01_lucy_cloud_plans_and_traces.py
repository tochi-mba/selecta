"""Add lucy_cloud_plans and lucy_cloud_traces (PR #210 Phase 5, ADR-0490 LR-0490-09).

Revision ID: lc0495pln01
Revises: bv0496tier01

Tenant data: both tables receive the forced PostgreSQL workspace isolation policy. A kept plan
is a person's own (the steps their Lucy ran, for a card's rerun); a staff trace holds no words
a person wrote and no song title (`selecta.lucy.cloud_trace`).

The tables are created from the live schema module. `COLUMNS` pins every column this revision
creates, so a column added to the module later is refused here and must arrive in its own
migration.
"""

from alembic import op

from selecta.lucy import cloud_plan_schema as schema

revision = "lc0495pln01"
down_revision = "bv0496tier01"
branch_labels = None
depends_on = None

COLUMNS = {
    "lucy_cloud_plans": (
        "workspace_id",
        "id",
        "conversation_id",
        "turn_id",
        "steps",
        "outcome",
        "seeds",
        "created_at",
    ),
    "lucy_cloud_traces": (
        "workspace_id",
        "id",
        "turn_id",
        "run_id",
        "plan_id",
        "kind",
        "deployment",
        "tier",
        "request_class",
        "slice",
        "ok",
        "duration_ms",
        "tokens_in",
        "tokens_out",
        "cost_usd",
        "steps",
        "issues",
        "created_at",
    ),
}
POLICY = "workspace_isolation"
SCOPE = "coalesce(current_setting('app.workspace_id', true), '')"
RULE = f"({SCOPE} = '' OR workspace_id = {SCOPE})"


def _tables():
    declared = {table.name: tuple(table.c.keys()) for table in schema.ALL_TABLES}
    if declared != COLUMNS:
        raise RuntimeError("The Lucy plans and traces schema changed; add a new migration")
    return schema.ALL_TABLES


def upgrade() -> None:
    bind = op.get_bind()
    for table in _tables():
        table.create(bind)
    if bind.dialect.name == "postgresql":
        for name in COLUMNS:
            op.execute(f'ALTER TABLE "{name}" ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE "{name}" FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY {POLICY} ON "{name}" USING {RULE} WITH CHECK {RULE}')


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for name in COLUMNS:
            op.execute(f'DROP POLICY IF EXISTS {POLICY} ON "{name}"')
    for table in reversed(_tables()):
        table.drop(bind)
