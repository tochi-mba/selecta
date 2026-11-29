"""Catalogue musical metadata: `local_songs.genre` and `local_songs.release_year`.

Revision ID: st0490meta01
Revises: st0480rights01

Allows Cloud's musical planner (`planner_core.vibes` & `planner_core.choose`) to see genre
families, cohesive journeys, throwbacks, and genre-appropriate blend lengths without ever
sending audio or file paths from the user's device.
"""

import sqlalchemy as sa
from alembic import op

revision = "st0490meta01"
down_revision = "st0480rights01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "local_songs" not in tables:
        return
    columns = {col["name"] for col in sa.inspect(bind).get_columns("local_songs")}
    if "genre" not in columns:
        op.add_column("local_songs", sa.Column("genre", sa.String(128), nullable=True))
    if "release_year" not in columns:
        op.add_column("local_songs", sa.Column("release_year", sa.Integer(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "local_songs" not in tables:
        return
    columns = {col["name"] for col in sa.inspect(bind).get_columns("local_songs")}
    with op.batch_alter_table("local_songs") as batch:
        if "release_year" in columns:
            batch.drop_column("release_year")
        if "genre" in columns:
            batch.drop_column("genre")
