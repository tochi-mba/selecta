"""Console configuration: per-account limits, platform settings with history, saved segments.

Revision ID: adm1206cfg01
Revises: lb1201tidy01

`account_limits` is tenant data and receives the forced PostgreSQL workspace isolation policy; a
transaction that names no workspace is a system transaction (the staff console's), which reads
every workspace. `platform_settings` and `staff_segments` name no workspace.

The tables are created from the live schema module. `COLUMNS` pins every column this revision
creates, so a column added to the module later is refused here and must arrive in its own
migration.
"""

from alembic import op

from selecta.admin import settings_schema as schema

revision = "adm1206cfg01"
down_revision = "lb1201tidy01"
branch_labels = None
depends_on = None

COLUMNS = {
    "account_limits": ("workspace_id", "id", "kind", "value", "reason", "actor", "created_at",
                       "ended_at", "ended_by"),
    "platform_settings": ("id", "key", "value", "reason", "actor", "created_at"),
    "staff_segments": ("id", "name", "definition", "actor", "created_at", "archived_at"),
}
TENANT = ("account_limits",)
POLICY = "workspace_isolation"
SCOPE = "coalesce(current_setting('app.workspace_id', true), '')"
RULE = f"({SCOPE} = '' OR workspace_id = {SCOPE})"


def _tables():
    declared = {table.name: tuple(table.c.keys()) for table in schema.ALL_TABLES}
    if declared != COLUMNS:
        raise RuntimeError("The console settings schema changed; add a new migration")
    return schema.ALL_TABLES


def upgrade() -> None:
    for table in _tables():
        table.create(op.get_bind())
    if op.get_bind().dialect.name == "postgresql":
        for name in TENANT:
            op.execute(f'ALTER TABLE "{name}" ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE "{name}" FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY {POLICY} ON "{name}" USING {RULE} WITH CHECK {RULE}')


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for name in TENANT:
            op.execute(f'DROP POLICY IF EXISTS {POLICY} ON "{name}"')
    for table in reversed(_tables()):
        table.drop(op.get_bind())
