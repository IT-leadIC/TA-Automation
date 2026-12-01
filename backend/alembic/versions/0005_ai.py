"""AI call records and scoring profiles.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TSTZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    t = "ai_analysis_results"
    op.create_table(
        t,
        sa.Column("task", sa.String(40), nullable=False),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("related_id", sa.Uuid(), nullable=True),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("model", sa.String(60), nullable=False),
        sa.Column("prompt_version", sa.String(40), nullable=False),
        sa.Column("input_sha256", sa.LargeBinary(32), nullable=False),
        sa.Column("redactions", pg.JSONB(), nullable=False),
        sa.Column("output", pg.JSONB(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error_code", sa.String(40), nullable=True),
        sa.Column("tokens_in", sa.Integer(), server_default="0", nullable=False),
        sa.Column("tokens_out", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cost_usd", sa.Numeric(10, 6), server_default="0", nullable=False),
        sa.Column("latency_ms", sa.Integer(), server_default="0", nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("status IN ('success', 'refused', 'error')", name=op.f("ck_ai_analysis_results_status_valid")),
        sa.ForeignKeyConstraint(["requested_by"], ["users.id"], name=op.f("fk_ai_analysis_results_requested_by_users"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_analysis_results")),
    )
    op.create_index("ix_ai_analysis_results_entity", t, ["entity_type", "entity_id", "created_at"])
    op.create_index("ix_ai_analysis_results_month", t, ["created_at"])

    t = "scoring_profiles"
    op.create_table(
        t,
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("weights", pg.JSONB(), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_scoring_profiles_created_by_users"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scoring_profiles")),
    )
    # At most one default profile.
    op.create_index("uq_scoring_profiles_default", t, ["is_default"], unique=True,
                    postgresql_where=sa.text("is_default"))


def downgrade() -> None:
    op.drop_table("scoring_profiles")
    op.drop_table("ai_analysis_results")
