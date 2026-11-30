"""Merge the harmonic sweep and service health migration heads.

Both were cut from rm0528free01 on parallel branches that land together in one pull request.

Revision ID: merge_1130_heads
Revises: es0479disc02, obs1130sh01
"""

revision = "merge_1130_heads"
down_revision = ("es0479disc02", "obs1130sh01")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Both parent migrations have already applied their schema changes."""


def downgrade() -> None:
    """The merge revision itself has no schema changes."""
