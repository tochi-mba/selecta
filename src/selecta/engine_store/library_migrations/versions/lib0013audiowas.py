"""Songs remember the audio id their file had before it changed: `songs.audio_id_was`, nullable.

Revision ID: lib0013audiowas
Revises: lib0012ismusic

A file replaced in place (same path, new audio) kept its analysis: the scan clears the hashes of a
changed file, so the hash job could not tell a tag edit from new audio (T-20261125-7491). The scan
now keeps the audio id the file had in this column when it clears `audio_id`; the hash job compares
it with the id it reads, and only a different one marks the analysis stale. No row is rewritten,
and an older SelectaDJ reading the file simply doesn't name the column.

The column can already be there (a file `recovery.recover` copied rows into); then nothing is added.
"""

import sqlalchemy as sa
from alembic import op

revision = "lib0013audiowas"
down_revision = "lib0012ismusic"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("songs")}
    if "audio_id_was" not in columns:
        op.add_column("songs", sa.Column("audio_id_was", sa.String(67), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("songs") as batch:
        batch.drop_column("audio_id_was")
