"""Add lucy_cloud_actions (Lucy's one-click actions, flag `lucy.actions`).

Revision ID: lc0498act01
Revises: pf0497idx01

Tenant data: the table receives the forced PostgreSQL workspace isolation policy, as every
`lucy_cloud_*` table does. A row is a change Lucy asked one person to make in their own
workspace, and what became of it (`selecta.lucy.cloud_action_schema`).

The table is created from the live schema module. `COLUMNS` pins every column this revision
creates, so a column added to the module later is refused here and must arrive in its own
migration.
"""

from alembic import op

from selecta.lucy import cloud_action_schema as schema

revision = "lc0498act01"
down_revision = "pf0497idx01"
branch_labels = None
depends_on = None

COLUMNS = {
    "lucy_cloud_actions": (
        "workspace_id",
        "id",
        "plan_id",
        "conversation_id",
        "turn_id",
        "user_id",
        "kind",
        "target",
        "status",
        "title",
        "summary",
        "preview",
        "options",
        "base",
        "resume",
        "result",
        "undo",
        "error",
        "run_on_page",
        "accept_key",
        "undo_key",
        "created_at",
        "updated_at",
    ),
}
POLICY = "workspace_isolation"
SCOPE = "coalesce(current_setting('app.workspace_id', true), '')"
RULE = f"({SCOPE} = '' OR workspace_id = {SCOPE})"


def _tables():
    declared = {table.name: tuple(table.c.keys()) for table in schema.ALL_TABLES}
    if declared != COLUMNS:
        raise RuntimeError("The Lucy actions schema changed; add a new migration")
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
