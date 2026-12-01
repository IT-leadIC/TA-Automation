"""Hiring steps: screenings, approval requests, client submissions, interviews, feedback, offers, joining;
bulk message batches.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

TSTZ = sa.DateTime(timezone=True)


def _stamps() -> list[sa.Column]:  # type: ignore[type-arg]
    return [sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", TSTZ, server_default=sa.func.now(), nullable=False)]


def _app_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["application_id"], ["candidate_applications.id"],
                                   name=op.f(f"fk_{table}_application_id_candidate_applications"), ondelete="CASCADE")


def _user_fk(table: str, col: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([col], ["users.id"], name=op.f(f"fk_{table}_{col}_users"), ondelete="SET NULL")


def upgrade() -> None:
    t = "candidate_screenings"
    op.create_table(
        t,
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("recruiter_id", sa.Uuid(), nullable=True),
        sa.Column("questions", pg.JSONB(), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("outcome IN ('proceed', 'hold', 'not_proceed')", name=op.f(f"ck_{t}_outcome_valid")),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name=op.f(f"ck_{t}_rating_range")),
        _app_fk(t), _user_fk(t, "recruiter_id"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
    )
    op.create_index(op.f(f"ix_{t}_application_id"), t, ["application_id"])

    t = "approval_requests"
    op.create_table(
        t,
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("note", sa.String(1000), nullable=True),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decision_note", sa.String(1000), nullable=True),
        sa.Column("decided_at", TSTZ, nullable=True),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("kind IN ('shortlist', 'client_submission', 'offer')", name=op.f(f"ck_{t}_kind_valid")),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected', 'withdrawn')",
                           name=op.f(f"ck_{t}_status_valid")),
        _app_fk(t), _user_fk(t, "requested_by"), _user_fk(t, "decided_by"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
    )
    op.create_index(op.f(f"ix_{t}_application_id"), t, ["application_id"])
    op.create_index("ix_approval_requests_status", t, ["status", "created_at"])

    t = "client_submissions"
    op.create_table(
        t,
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("client_contact_id", sa.Uuid(), nullable=True),
        sa.Column("resume_id", sa.Uuid(), nullable=True),
        sa.Column("profile_summary", sa.Text(), nullable=False),
        sa.Column("include_ctc", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("delivery", sa.String(20), server_default="email", nullable=False),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        sa.Column("message_id", sa.String(300), nullable=True),
        sa.Column("submitted_at", TSTZ, nullable=True),
        sa.Column("submitted_by", sa.Uuid(), nullable=True),
        sa.Column("client_feedback", sa.Text(), nullable=True),
        sa.Column("feedback_at", TSTZ, nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_stamps(),
        sa.CheckConstraint("status IN ('draft', 'pending_approval', 'approved', 'submitted', 'shortlisted', "
                           "'rejected', 'on_hold', 'withdrawn')", name=op.f(f"ck_{t}_status_valid")),
        _app_fk(t), _user_fk(t, "submitted_by"), _user_fk(t, "created_by"),
        sa.ForeignKeyConstraint(["client_contact_id"], ["client_contacts.id"],
                                name=op.f(f"fk_{t}_client_contact_id_client_contacts"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["resume_id"], ["candidate_resumes.id"],
                                name=op.f(f"fk_{t}_resume_id_candidate_resumes"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
    )
    op.create_index(op.f(f"ix_{t}_application_id"), t, ["application_id"])

    t = "interviews"
    op.create_table(
        t,
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("round_no", sa.Integer(), nullable=False),
        sa.Column("round_type", sa.String(20), nullable=False),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("starts_at", TSTZ, nullable=False),
        sa.Column("ends_at", TSTZ, nullable=False),
        sa.Column("location", sa.String(500), nullable=True),
        sa.Column("interviewers", pg.JSONB(), nullable=False),
        sa.Column("status", sa.String(20), server_default="scheduled", nullable=False),
        sa.Column("invite_uid", sa.String(200), nullable=False),
        sa.Column("invite_sequence", sa.Integer(), server_default="0", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_stamps(),
        sa.CheckConstraint("round_type IN ('technical', 'managerial', 'hr', 'client')",
                           name=op.f(f"ck_{t}_round_type_valid")),
        sa.CheckConstraint("mode IN ('video', 'in_person', 'phone')", name=op.f(f"ck_{t}_mode_valid")),
        sa.CheckConstraint("status IN ('scheduled', 'completed', 'no_show', 'cancelled')",
                           name=op.f(f"ck_{t}_status_valid")),
        sa.CheckConstraint("ends_at > starts_at", name=op.f(f"ck_{t}_ends_after_start")),
        _app_fk(t), _user_fk(t, "created_by"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
    )
    op.create_index(op.f(f"ix_{t}_application_id"), t, ["application_id"])
    op.create_index("ix_interviews_starts_at", t, ["starts_at"])

    t = "interview_feedback"
    op.create_table(
        t,
        sa.Column("interview_id", sa.Uuid(), nullable=False),
        sa.Column("interviewer_user_id", sa.Uuid(), nullable=True),
        sa.Column("interviewer_name", sa.String(200), nullable=False),
        sa.Column("ratings", pg.JSONB(), nullable=False),
        sa.Column("recommendation", sa.String(20), nullable=False),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.Column("recorded_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("recommendation IN ('hire', 'no_hire', 'hold')", name=op.f(f"ck_{t}_recommendation_valid")),
        sa.ForeignKeyConstraint(["interview_id"], ["interviews.id"], name=op.f(f"fk_{t}_interview_id_interviews"),
                                ondelete="CASCADE"),
        _user_fk(t, "interviewer_user_id"), _user_fk(t, "recorded_by"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
    )
    op.create_index(op.f(f"ix_{t}_interview_id"), t, ["interview_id"])

    t = "offers"
    op.create_table(
        t,
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("designation", sa.String(200), nullable=False),
        sa.Column("offered_ctc", sa.Numeric(14, 2), nullable=False),
        sa.Column("expected_ctc", sa.Numeric(14, 2), nullable=True),
        sa.Column("joining_date", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column("approved_at", TSTZ, nullable=True),
        sa.Column("released_at", TSTZ, nullable=True),
        sa.Column("responded_at", TSTZ, nullable=True),
        sa.Column("decline_reason", sa.String(500), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_stamps(),
        sa.CheckConstraint("status IN ('draft', 'pending_approval', 'approved', 'released', 'accepted', 'declined', "
                           "'revoked')", name=op.f(f"ck_{t}_status_valid")),
        sa.CheckConstraint("offered_ctc > 0", name=op.f(f"ck_{t}_offered_ctc_positive")),
        _app_fk(t), _user_fk(t, "approved_by"), _user_fk(t, "created_by"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
    )
    op.create_index(op.f(f"ix_{t}_application_id"), t, ["application_id"])

    t = "joining_records"
    op.create_table(
        t,
        sa.Column("offer_id", sa.Uuid(), nullable=False),
        sa.Column("expected_on", sa.Date(), nullable=True),
        sa.Column("joined_on", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), server_default="awaiting", nullable=False),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column("confirmed_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_stamps(),
        sa.CheckConstraint("status IN ('awaiting', 'joined', 'no_show', 'deferred')", name=op.f(f"ck_{t}_status_valid")),
        sa.ForeignKeyConstraint(["offer_id"], ["offers.id"], name=op.f(f"fk_{t}_offer_id_offers"), ondelete="CASCADE"),
        _user_fk(t, "confirmed_by"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
        sa.UniqueConstraint("offer_id", name="uq_joining_records_offer_id"),
    )

    op.add_column("communications", sa.Column("bulk_batch_id", sa.Uuid(), nullable=True))
    op.create_index(op.f("ix_communications_bulk_batch_id"), "communications", ["bulk_batch_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_communications_bulk_batch_id"), table_name="communications")
    op.drop_column("communications", "bulk_batch_id")
    for t in ("joining_records", "offers", "interview_feedback", "interviews", "client_submissions",
              "approval_requests", "candidate_screenings"):
        op.drop_table(t)
