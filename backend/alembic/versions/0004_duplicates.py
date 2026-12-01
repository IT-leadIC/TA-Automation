"""Duplicate review cases and merge history.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

TSTZ = sa.DateTime(timezone=True)


def _fk(table: str, column: str, target: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([column], [f"{target}.id"], name=op.f(f"fk_{table}_{column}_{target}"),
                                   ondelete=ondelete)


def upgrade() -> None:
    t = "duplicate_review_cases"
    op.create_table(
        t,
        sa.Column("candidate_a_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_b_id", sa.Uuid(), nullable=False),
        sa.Column("classification", sa.String(20), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 2), nullable=False),
        sa.Column("reasons", pg.JSONB(), nullable=False),
        sa.Column("status", sa.String(20), server_default="open", nullable=False),
        sa.Column("review_note", sa.String(1000), nullable=True),
        sa.Column("reviewed_by", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", TSTZ, nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("classification IN ('exact', 'high', 'medium', 'low')",
                           name=op.f("ck_duplicate_review_cases_classification_valid")),
        sa.CheckConstraint("status IN ('open', 'investigating', 'kept_separate', 'merged', 'superseded')",
                           name=op.f("ck_duplicate_review_cases_status_valid")),
        sa.CheckConstraint("candidate_a_id <> candidate_b_id", name=op.f("ck_duplicate_review_cases_distinct_candidates")),
        _fk(t, "candidate_a_id", "candidates", "CASCADE"),
        _fk(t, "candidate_b_id", "candidates", "CASCADE"),
        _fk(t, "reviewed_by", "users", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_duplicate_review_cases")),
    )
    # One case per pair, whichever way round, for ever (a "keep separate" decision is remembered).
    op.create_index("uq_duplicate_review_cases_pair", t,
                    [sa.text("LEAST(candidate_a_id, candidate_b_id)"), sa.text("GREATEST(candidate_a_id, candidate_b_id)")],
                    unique=True)
    op.create_index("ix_duplicate_review_cases_open", t, ["status", "classification"],
                    postgresql_where=sa.text("status IN ('open', 'investigating')"))
    op.create_index("ix_duplicate_review_cases_b", t, ["candidate_b_id"])
    op.create_index(op.f("ix_duplicate_review_cases_candidate_a_id"), t, ["candidate_a_id"])

    t = "candidate_merge_history"
    op.create_table(
        t,
        sa.Column("master_id", sa.Uuid(), nullable=False),
        sa.Column("merged_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.Column("master_snapshot", pg.JSONB(), nullable=False),
        sa.Column("merged_snapshot", pg.JSONB(), nullable=False),
        sa.Column("field_choices", pg.JSONB(), nullable=False),
        sa.Column("moved", pg.JSONB(), nullable=False),
        sa.Column("conflicts", pg.JSONB(), nullable=False),
        sa.Column("note", sa.String(1000), nullable=True),
        sa.Column("master_version_after", sa.Integer(), nullable=False),
        sa.Column("merged_by", sa.Uuid(), nullable=True),
        sa.Column("merged_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("unmerged_by", sa.Uuid(), nullable=True),
        sa.Column("unmerged_at", TSTZ, nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        _fk(t, "master_id", "candidates", "RESTRICT"),
        _fk(t, "merged_id", "candidates", "RESTRICT"),
        _fk(t, "case_id", "duplicate_review_cases", "SET NULL"),
        _fk(t, "merged_by", "users", "SET NULL"),
        _fk(t, "unmerged_by", "users", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_candidate_merge_history")),
    )
    op.create_index(op.f("ix_candidate_merge_history_master_id"), t, ["master_id"])
    op.create_index(op.f("ix_candidate_merge_history_merged_id"), t, ["merged_id"])


def downgrade() -> None:
    op.drop_table("candidate_merge_history")
    op.drop_table("duplicate_review_cases")
