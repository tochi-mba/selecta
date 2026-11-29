"""Shared seam render cache index and saved-mix render reviews (Phase 6).

Revision ID: st0492seam01
Revises: st0491mode01

Creates:
- `shared_seam_renders`: global tenant-free cache index for deterministic post-selection Cloud
  transition renders (dual-original possession checked before every cross-workspace read).
- `mix_render_reviews`: workspace-isolated table with PostgreSQL fail-closed RLS tracking
  accepted transition render digests per mix for listening notices.
"""

import sqlalchemy as sa
from alembic import op

from selecta.engine_store import mix_review_schema
from selecta.storage import seam_cache_schema

revision = "st0492seam01"
down_revision = "st0491mode01"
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
    tables = set(sa.inspect(bind).get_table_names())
    for table in seam_cache_schema.ALL_TABLES:
        if table.name not in tables:
            table.create(bind)
    for table in mix_review_schema.ALL_TABLES:
        if table.name not in tables:
            table.create(bind)
            _enable_rls(bind, table.name)


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table in reversed(mix_review_schema.ALL_TABLES):
        if table.name in tables:
            op.drop_table(table.name)
    for table in reversed(seam_cache_schema.ALL_TABLES):
        if table.name in tables:
            op.drop_table(table.name)
