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
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    if "local_songs" not in tables:
        return
    columns = {col["name"] for col in insp.get_columns("local_songs")}
    checks = {c["name"] for c in insp.get_check_constraints("local_songs") if c.get("name")}
    with op.batch_alter_table("local_songs") as batch:
        if "genre" not in columns:
            batch.add_column(sa.Column("genre", sa.String(128), nullable=True))
        if "release_year" not in columns:
            batch.add_column(sa.Column("release_year", sa.Integer(), nullable=True))
        if "ck_local_songs_release_year" not in checks:
            batch.create_check_constraint(
                op.f("ck_local_songs_release_year"),
                "release_year IS NULL OR (release_year >= 1900 AND release_year <= 2200)",
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    if "local_songs" not in tables:
        return
    columns = {col["name"] for col in insp.get_columns("local_songs")}
    checks = [
        c["name"]
        for c in insp.get_check_constraints("local_songs")
        if c.get("name") and "release_year" in str(c.get("sqltext", ""))
    ]
    with op.batch_alter_table("local_songs") as batch:
        for ck in checks:
            batch.drop_constraint(op.f(ck), type_="check")
        if "release_year" in columns:
            batch.drop_column("release_year")
        if "genre" in columns:
            batch.drop_column("genre")
