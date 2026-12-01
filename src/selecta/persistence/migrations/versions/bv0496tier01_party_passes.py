"""Add party_passes, the Party Night Pass ledger (PR #210 Phase 6, flag `billing.party_pass`).

Revision ID: bv0496tier01
Revises: tg0494tst01

Tenant data: the table receives the forced PostgreSQL workspace isolation policy.

The table is created from the live schema module. `COLUMNS` pins every column this revision
creates, so a column added to the module later is refused here and must arrive in its own
migration.
"""

from alembic import op

from selecta.billing import schema

revision = "bv0496tier01"
down_revision = "tg0494tst01"
branch_labels = None
depends_on = None

COLUMNS = {
    "party_passes": (
        "id",
        "workspace_id",
        "payment_id",
        "bought_at",
        "expires_at",
        "room_id",
        "used_at",
        "created_at",
    ),
}
POLICY = "workspace_isolation"
SCOPE = "coalesce(current_setting('app.workspace_id', true), '')"
RULE = f"({SCOPE} = '' OR workspace_id = {SCOPE})"


def _tables():
    tables = [schema.party_passes]
    declared = {table.name: tuple(table.c.keys()) for table in tables}
    if declared != COLUMNS:
        raise RuntimeError("The party pass schema changed; add a new migration")
    return tables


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
