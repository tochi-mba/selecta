"""Cloud harmonic matches: which songs the account's harmonic sweep has compared (ADR-0479).

Revision ID: es0479disc02
Revises: rm0528free01

Creates `discovery_swept` from `engine_store.schema` (`cloud.harmonic_matches`,
`engine_store.harmonic`): one row per song the sweep has compared with every other song marked
there, with a stamp of the song's facts at the time. The Desktop's sweep marks every pair
(`discovery_comparisons`), which for a Cloud library of a few thousand songs would be millions of
rows; one a song is enough, because a song is only marked once it has been compared with every
song marked before it. Its key starts with the workspace, both columns point at the workspace's
own catalogue song (deleted with it), and it gets the fail-closed `workspace_isolation` policy of
`es0479disc01`: a transaction that names no workspace sees and writes no rows. It holds no audio,
path or file name.

A Desktop library file never meets this table: the Desktop sweep keeps its pair marks.

`COLUMNS` pins what this revision creates, so a column added to the module later must arrive in
its own migration.
"""

import sqlalchemy as sa
from alembic import op

from selecta.engine_store import schema

revision = "es0479disc02"
down_revision = "rm0528free01"
branch_labels = None
depends_on = None

COLUMNS = {"discovery_swept": ("workspace_id", "song_id", "stamp")}
TABLES = tuple(COLUMNS)
POLICY = "workspace_isolation"
# No coalesce and no '' branch: an unset or empty workspace matches no row.
RULE = "(workspace_id = current_setting('app.workspace_id', true))"


def _tables():
    mine = (schema.discovery_swept,)
    declared = {table.name: tuple(table.c.keys()) for table in mine}
    if declared != COLUMNS:
        raise RuntimeError("The engine store schema changed; add a new migration")
    return mine


def upgrade() -> None:
    bind = op.get_bind()
    there = set(sa.inspect(bind).get_table_names())
    for table in _tables():
        if table.name not in there:
            table.create(bind)
    if bind.dialect.name == "postgresql":
        for name in TABLES:
            op.execute(f'ALTER TABLE "{name}" ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE "{name}" FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY {POLICY} ON "{name}" USING {RULE} WITH CHECK {RULE}')


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for name in TABLES:
            op.execute(f'DROP POLICY IF EXISTS {POLICY} ON "{name}"')
    there = set(sa.inspect(bind).get_table_names())
    for table in reversed(_tables()):
        if table.name in there:
            table.drop(bind)
