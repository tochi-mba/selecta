"""Workspace music storage mode and durable migration progress tables.

Revision ID: st0491mode01
Revises: st0490meta01

Adds explicit `music_storage_mode` ('device' | 'cloud' | NULL) and monotonic
`music_storage_revision` to `workspaces`, plus tenant-isolated `workspace_storage_migrations`
and `workspace_storage_migration_items` tables with PostgreSQL fail-closed RLS policies.
"""

import sqlalchemy as sa
from alembic import op

from selecta.identity import storage_mode_schema

revision = "st0491mode01"
down_revision = "st0490meta01"
branch_labels = None
depends_on = None

POLICY = "workspace_isolation"
RULE = "(workspace_id = current_setting('app.workspace_id', true))"


def _enable_rls(bind, table_name: str) -> None:
    if bind.dialect.name == "postgresql":
        op.execute(f'ALTER TABLE "{table_name}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table_name}" FORCE ROW LEVEL SECURITY')
        op.execute(f'CREATE POLICY {POLICY} ON "{table_name}" USING {RULE} WITH CHECK {RULE}')


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    if "workspaces" in tables:
        columns = {col["name"] for col in insp.get_columns("workspaces")}
        checks = {c["name"] for c in insp.get_check_constraints("workspaces") if c.get("name")}
        with op.batch_alter_table("workspaces") as batch:
            if "music_storage_mode" not in columns:
                batch.add_column(sa.Column("music_storage_mode", sa.String(16), nullable=True))
            if "music_storage_revision" not in columns:
                batch.add_column(
                    sa.Column(
                        "music_storage_revision",
                        sa.BigInteger(),
                        nullable=False,
                        server_default=sa.text("1"),
                    )
                )
            if "music_storage_updated_at" not in columns:
                batch.add_column(sa.Column("music_storage_updated_at", sa.Float(), nullable=True))
            if "music_storage_updated_by" not in columns:
                batch.add_column(
                    sa.Column("music_storage_updated_by", sa.String(36), nullable=True)
                )
            if "ck_workspaces_music_storage_mode" not in checks:
                batch.create_check_constraint(
                    op.f("ck_workspaces_music_storage_mode"),
                    "music_storage_mode IS NULL OR music_storage_mode IN ('device', 'cloud')",
                )
            if "ck_workspaces_music_storage_revision_positive" not in checks:
                batch.create_check_constraint(
                    op.f("ck_workspaces_music_storage_revision_positive"),
                    "music_storage_revision >= 1",
                )
    for table in storage_mode_schema.ALL_TABLES:
        if table.name not in tables:
            table.create(bind)
            _enable_rls(bind, table.name)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    for table in reversed(storage_mode_schema.ALL_TABLES):
        if table.name in tables:
            op.drop_table(table.name)
    if "workspaces" in tables:
        columns = {col["name"] for col in insp.get_columns("workspaces")}
        checks = [
            c["name"]
            for c in insp.get_check_constraints("workspaces")
            if c.get("name")
            and ("music_storage_mode" in str(c.get("sqltext", ""))
                 or "music_storage_revision" in str(c.get("sqltext", "")))
        ]
        with op.batch_alter_table("workspaces") as batch:
            for ck in checks:
                batch.drop_constraint(op.f(ck), type_="check")
            for col in (
                "music_storage_updated_by",
                "music_storage_updated_at",
                "music_storage_revision",
                "music_storage_mode",
            ):
                if col in columns:
                    batch.drop_column(col)
