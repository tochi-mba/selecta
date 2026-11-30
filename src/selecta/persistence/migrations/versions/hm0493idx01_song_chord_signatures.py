"""Add song_chord_signatures table for O(N) transposition-invariant harmonic indexing.

Revision ID: hm0493idx01
Revises: st1130chk01
"""

from alembic import op

from selecta.engine_store import chord_index_schema as schema

revision = "hm0493idx01"
down_revision = "st1130chk01"
branch_labels = None
depends_on = None

COLUMNS = {
    "song_chord_signatures": (
        "workspace_id",
        "song_id",
        "stamp",
        "bpm",
        "beats_per_bar",
        "bar_count",
        "buckets",
        "updated_at",
    )
}
POLICY = "workspace_isolation"
SCOPE = "coalesce(current_setting('app.workspace_id', true), '')"
RULE = f"({SCOPE} = '' OR workspace_id = {SCOPE})"


def _tables():
    declared = {table.name: tuple(table.c.keys()) for table in schema.ALL_TABLES}
    if declared != COLUMNS:
        raise RuntimeError("The song_chord_signatures schema changed; add a new migration")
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
