"""Rooms: the first room is on us (flag `rooms.first_free`, to-do T-20261126-528f).

Revision ID: rm0528free01
Revises: sv1129mh01

Creates:
- `room_free_grants`: one row per workspace that has used (or been refused) its free room.
  Tenant data: it receives the forced PostgreSQL workspace isolation policy, and a transaction
  that names no workspace reads every row, which the Rooms maintenance sweep needs.
- `room_free_spent`: keyed hashes of emails that have had a free room, written only while
  `rooms.first_free_memory` is on. It names no workspace and no person, so it has no policy.

The tables are created from the live schema module. `COLUMNS` pins every column this revision
creates, so a column added to the module later is refused here and must arrive in its own
migration.
"""

from alembic import op

from selecta.rooms import schema

revision = "rm0528free01"
down_revision = "sv1129mh01"
branch_labels = None
depends_on = None

COLUMNS = {
    "room_free_grants": (
        "id",
        "workspace_id",
        "owner_user_id",
        "owner_key",
        "room_id",
        "claimed_at",
    ),
    "room_free_spent": ("owner_key", "spent_at"),
}
TENANT_TABLES = ("room_free_grants",)
POLICY = "workspace_isolation"
SCOPE = "coalesce(current_setting('app.workspace_id', true), '')"
RULE = f"({SCOPE} = '' OR workspace_id = {SCOPE})"


def _tables():
    tables = (schema.room_free_grants, schema.room_free_spent)
    declared = {table.name: tuple(table.c.keys()) for table in tables}
    if declared != COLUMNS:
        raise RuntimeError("The free room schema changed; add a new migration")
    return tables


def upgrade() -> None:
    for table in _tables():
        table.create(op.get_bind())
    if op.get_bind().dialect.name == "postgresql":
        for name in TENANT_TABLES:
            op.execute(f'ALTER TABLE "{name}" ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE "{name}" FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY {POLICY} ON "{name}" USING {RULE} WITH CHECK {RULE}')


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for name in TENANT_TABLES:
            op.execute(f'DROP POLICY IF EXISTS {POLICY} ON "{name}"')
    for table in reversed(_tables()):
        table.drop(op.get_bind())
