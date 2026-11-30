"""Service health: API processes, their measured minutes and hours, and browsers' reports.

Revision ID: obs1130sh01
Revises: rm0528free01

Creates (`selecta.observability.health_schema`):
- `service_processes` and `service_health_buckets`: platform tables, no workspace, no person:
  no policy.
- `connection_episodes`: tenant data (the workspace a browser's report came from). It receives
  the forced PostgreSQL workspace isolation policy; a transaction that names no workspace reads
  every row, which the staff console's Service health page and the retention sweep need.

Adds `ix_upload_sessions_updated_at`, so the page counts recent uploads without a full scan.

The tables are created from the live schema module. `COLUMNS` pins every column this revision
creates, so a column added to the module later is refused here and must arrive in its own
migration.
"""

from alembic import op

from selecta.observability import health_schema as schema

revision = "obs1130sh01"
down_revision = "rm0528free01"
branch_labels = None
depends_on = None

COLUMNS = {
    "service_processes": (
        "process_id",
        "service",
        "host",
        "started_at",
        "last_seen_at",
        "stopped_at",
        "memory_limit_bytes",
        "gauges",
    ),
    "service_health_buckets": ("process_id", "span", "start", "data", "updated_at"),
    "connection_episodes": ("id", "workspace_id", "kind", "lasted_ms", "ended", "ended_at"),
}
TENANT_TABLES = ("connection_episodes",)
POLICY = "workspace_isolation"
SCOPE = "coalesce(current_setting('app.workspace_id', true), '')"
RULE = f"({SCOPE} = '' OR workspace_id = {SCOPE})"
UPLOAD_INDEX = "ix_upload_sessions_updated_at"


def _tables():
    declared = {table.name: tuple(table.c.keys()) for table in schema.ALL_TABLES}
    if declared != COLUMNS:
        raise RuntimeError("The service health schema changed; add a new migration")
    return schema.ALL_TABLES


def upgrade() -> None:
    for table in _tables():
        table.create(op.get_bind())
    if op.get_bind().dialect.name == "postgresql":
        for name in TENANT_TABLES:
            op.execute(f'ALTER TABLE "{name}" ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE "{name}" FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY {POLICY} ON "{name}" USING {RULE} WITH CHECK {RULE}')
    op.create_index(UPLOAD_INDEX, "upload_sessions", ["updated_at"])


def downgrade() -> None:
    op.drop_index(UPLOAD_INDEX, table_name="upload_sessions")
    if op.get_bind().dialect.name == "postgresql":
        for name in TENANT_TABLES:
            op.execute(f'DROP POLICY IF EXISTS {POLICY} ON "{name}"')
    for table in reversed(_tables()):
        table.drop(op.get_bind())
