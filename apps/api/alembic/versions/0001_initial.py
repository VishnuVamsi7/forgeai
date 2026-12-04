"""Initial schema — all 8 v2 tables (ARCHITECTURE_V2.md data model).

Revision ID: 0001
Revises:
Create Date: 2026-12-03

JSON columns use sa.JSON (SQLite + Postgres compatible — no JSONB).
Primary keys are UUID strings.
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("idea", sa.Text(), nullable=False),
        sa.Column("share_key", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("share_key"),
    )
    op.create_index("ix_projects_share_key", "projects", ["share_key"])

    op.create_table(
        "prds",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"],
                                ondelete="CASCADE"),
    )
    op.create_index("ix_prds_project_id", "prds", ["project_id"])

    op.create_table(
        "designs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("prd_version", sa.Integer(), nullable=False),
        sa.Column("design_system", sa.JSON(), nullable=False),
        sa.Column("screens", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"],
                                ondelete="CASCADE"),
    )
    op.create_index("ix_designs_project_id", "designs", ["project_id"])

    op.create_table(
        "codegens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("design_id", sa.String(36), nullable=True),
        sa.Column("frontend_files", sa.JSON(), nullable=False),
        sa.Column("backend_files", sa.JSON(), nullable=False),
        sa.Column("contract_result", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["design_id"], ["designs.id"],
                                ondelete="SET NULL"),
    )
    op.create_index("ix_codegens_project_id", "codegens", ["project_id"])

    op.create_table(
        "gate_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("codegen_id", sa.String(36), nullable=False),
        sa.Column("verdict", sa.String(20), nullable=False),
        sa.Column("rounds", sa.JSON(), nullable=False),
        sa.Column("findings", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["codegen_id"], ["codegens.id"],
                                ondelete="CASCADE"),
    )
    op.create_index("ix_gate_runs_codegen_id", "gate_runs", ["codegen_id"])

    op.create_table(
        "agent_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("agent", sa.String(50), nullable=False),
        sa.Column("input_summary", sa.Text(), nullable=False),
        sa.Column("output_summary", sa.Text(), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("tokens", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"],
                                ondelete="CASCADE"),
    )
    op.create_index("ix_agent_runs_project_id", "agent_runs", ["project_id"])

    op.create_table(
        "comments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("prd_id", sa.String(36), nullable=False),
        sa.Column("section", sa.String(200), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["prd_id"], ["prds.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_comments_prd_id", "comments", ["prd_id"])

    op.create_table(
        "usage_daily",
        sa.Column("date", sa.Date(), primary_key=True),
        sa.Column("tokens_used", sa.Integer(), nullable=False),
        sa.Column("model_runs", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("usage_daily")
    op.drop_index("ix_comments_prd_id", table_name="comments")
    op.drop_table("comments")
    op.drop_index("ix_agent_runs_project_id", table_name="agent_runs")
    op.drop_table("agent_runs")
    op.drop_index("ix_gate_runs_codegen_id", table_name="gate_runs")
    op.drop_table("gate_runs")
    op.drop_index("ix_codegens_project_id", table_name="codegens")
    op.drop_table("codegens")
    op.drop_index("ix_designs_project_id", table_name="designs")
    op.drop_table("designs")
    op.drop_index("ix_prds_project_id", table_name="prds")
    op.drop_table("prds")
    op.drop_index("ix_projects_share_key", table_name="projects")
    op.drop_table("projects")
