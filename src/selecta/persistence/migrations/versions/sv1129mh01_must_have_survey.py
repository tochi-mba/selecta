"""The must-have survey: one row per workspace and member (`selecta.survey`).

Revision ID: sv1129mh01
Revises: st0492seam01

Tenant data: `must_have_survey` receives the forced PostgreSQL workspace isolation policy. A
transaction that names no workspace is a system transaction and reads every workspace, which the
staff console's tally, the daily retention sweep and account erasure need.

The table is created from the live schema module. `COLUMNS` pins every column this revision
creates, so a column added to the module later is refused here and must arrive in its own
migration.
"""

from alembic import op

from selecta.survey import schema

revision = "sv1129mh01"
down_revision = "st0492seam01"
branch_labels = None
depends_on = None

COLUMNS = {
    "must_have_survey": (
        "workspace_id",
        "user_id",
        "status",
        "dismissals",
        "last_dismissed_at",
        "feeling",
        "who_benefits",
        "main_benefit",
        "improve",
        "plan_id",
        "answered_at",
        "created_at",
        "updated_at",
    ),
}
TABLES = tuple(COLUMNS)
POLICY = "workspace_isolation"
SCOPE = "coalesce(current_setting('app.workspace_id', true), '')"
RULE = f"({SCOPE} = '' OR workspace_id = {SCOPE})"


def _tables():
    declared = {table.name: tuple(table.c.keys()) for table in schema.ALL_TABLES}
    if declared != COLUMNS or tuple(declared) != TABLES:
        raise RuntimeError("The survey schema changed; add a new migration")
    return schema.ALL_TABLES


def upgrade() -> None:
    for table in _tables():
        table.create(op.get_bind())
    if op.get_bind().dialect.name == "postgresql":
        for name in TABLES:
            op.execute(f'ALTER TABLE "{name}" ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE "{name}" FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY {POLICY} ON "{name}" USING {RULE} WITH CHECK {RULE}')


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for name in TABLES:
            op.execute(f'DROP POLICY IF EXISTS {POLICY} ON "{name}"')
    for table in reversed(_tables()):
        table.drop(op.get_bind())
