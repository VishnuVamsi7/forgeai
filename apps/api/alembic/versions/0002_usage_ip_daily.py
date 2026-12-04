"""Per-visitor daily budget table + design provenance columns.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03

Why ``usage_ip_daily`` exists: ARCHITECTURE_V2.md's table list
predates the per-IP requirement — v1 already enforced a per-visitor
cap (60k tokens/day) in memory, and the DB-backed port needs a table
for it. ``usage_daily`` alone only holds the global counters. The IP
is stored only as a truncated sha256 hash (first 12 chars), never raw.

Also adds ``designs.generated_by`` / ``designs.fallback_reason`` so
the v2 frontend can show the same honest template-mode banner for
the design step that the PRD step gets from its persisted content
(the designer agent's ``generated_by`` / ``fallback_reason`` were
previously only in the transient agent output, not the DB).
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "usage_ip_daily",
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("ip_hash", sa.String(12), nullable=False),
        sa.Column("tokens_used", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("date", "ip_hash"),
    )
    op.add_column("designs",
                  sa.Column("generated_by", sa.String(100),
                            nullable=False, server_default="template"))
    op.add_column("designs",
                  sa.Column("fallback_reason", sa.Text(),
                            nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("designs", "fallback_reason")
    op.drop_column("designs", "generated_by")
    op.drop_table("usage_ip_daily")
