"""Data-subject requests; the retention renewal date on candidates.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

TSTZ = sa.DateTime(timezone=True)


def _user_fk(t: str, col: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([col], ["users.id"], name=op.f(f"fk_{t}_{col}_users"), ondelete="SET NULL")


def upgrade() -> None:
    op.add_column("candidates", sa.Column("retention_notice_at", TSTZ, nullable=True))

    t = "data_subject_requests"
    op.create_table(
        t,
        sa.Column("candidate_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), server_default="open", nullable=False),
        sa.Column("received_on", sa.Date(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("channel", sa.String(100), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("assigned_to", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("closed_by", sa.Uuid(), nullable=True),
        sa.Column("closed_at", TSTZ, nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('access', 'correction', 'erasure', 'consent_withdrawal', 'grievance')",
                           name=op.f(f"ck_{t}_kind_valid")),
        sa.CheckConstraint("status IN ('open', 'in_progress', 'completed', 'rejected')",
                           name=op.f(f"ck_{t}_status_valid")),
        sa.ForeignKeyConstraint(["candidate_id"], ["candidates.id"], name=op.f(f"fk_{t}_candidate_id_candidates"),
                                ondelete="SET NULL"),
        _user_fk(t, "assigned_to"), _user_fk(t, "created_by"), _user_fk(t, "closed_by"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
    )
    op.create_index(op.f(f"ix_{t}_candidate_id"), t, ["candidate_id"])
    op.create_index("ix_data_subject_requests_status", t, ["status", "due_on"])


def downgrade() -> None:
    op.drop_table("data_subject_requests")
    op.drop_column("candidates", "retention_notice_at")
