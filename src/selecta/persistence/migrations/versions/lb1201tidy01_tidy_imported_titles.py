"""Tidy titles imported with a track number or their own artist inside (T-20261201-cb91).

Revision ID: lb1201tidy01
Revises: dv0475sleep01

Device imports and uploads before 2026-12-06 kept a tagged title as the file had it, so a song
could be "019 - Tiesto - Beautiful Places" by Tiesto. Registration now tidies the title
(`catalogue_link.tidy_title`); this pass does the same once for the rows already there. It only
rewrites a title that starts with a track number or with the song's own artist and a dash, which
no title a person typed in looks like, and it changes nothing else on the row. No schema change.
"""

import sqlalchemy as sa
from alembic import op

revision = "lb1201tidy01"
down_revision = "dv0475sleep01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from selecta.storage.catalogue_link import tidy_title

    songs = sa.table(
        "local_songs",
        sa.column("id", sa.Integer),
        sa.column("title", sa.String),
        sa.column("artist", sa.String),
    )
    connection = op.get_bind()
    rows = connection.execute(sa.select(songs.c.id, songs.c.title, songs.c.artist)).all()
    for row in rows:
        title = row.title or ""
        tidy = tidy_title(title, row.artist or "")
        if tidy and tidy != title.strip():
            connection.execute(songs.update().where(songs.c.id == row.id).values(title=tidy))


def downgrade() -> None:
    # the old titles were the file's clutter; there is nothing worth putting back
    pass
