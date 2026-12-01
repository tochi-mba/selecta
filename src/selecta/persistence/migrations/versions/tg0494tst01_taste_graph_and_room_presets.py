"""Add song_favourites, workspace_listening_events, room_host_presets, and lucy_cloud_memory.

Revision ID: tg0494tst01
Revises: hm0493idx01
"""

from alembic import op

from selecta.taste import schema

revision = "tg0494tst01"
down_revision = "hm0493idx01"
branch_labels = None
depends_on = None

COLUMNS = {
    "song_favourites": ("workspace_id", "song_id", "created_at"),
    "workspace_listening_events": (
        "id",
        "workspace_id",
        "song_id",
        "event",
        "heard_seconds",
        "created_at",
    ),
    "room_host_presets": (
        "id",
        "workspace_id",
        "name",
        "settings",
        "created_at",
        "updated_at",
    ),
    "lucy_cloud_memory": (
        "id",
        "workspace_id",
        "kind",
        "subject",
        "value",
        "forgotten",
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
        raise RuntimeError("The taste schema changed; add a new migration")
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
