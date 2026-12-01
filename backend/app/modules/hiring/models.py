"""Hiring steps on an application: screening, approvals, client submissions, interviews, offers, joining
(docs/02 section E). Everything hangs off ``candidate_applications``, never off the candidate."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPrimaryKey

APPROVAL_KINDS = ("shortlist", "client_submission", "offer")
APPROVAL_STATUSES = ("pending", "approved", "rejected", "withdrawn")
SUBMISSION_STATUSES = ("draft", "pending_approval", "approved", "submitted", "shortlisted", "rejected", "on_hold",
                       "withdrawn")
ROUND_TYPES = ("technical", "managerial", "hr", "client")
MODES = ("video", "in_person", "phone")
INTERVIEW_STATUSES = ("scheduled", "completed", "no_show", "cancelled")
RECOMMENDATIONS = ("hire", "no_hire", "hold")
OFFER_STATUSES = ("draft", "pending_approval", "approved", "released", "accepted", "declined", "revoked")
JOINING_STATUSES = ("awaiting", "joined", "no_show", "deferred")


def _in(values: tuple[str, ...]) -> str:
    return f"IN {values!r}"


class Screening(UUIDPrimaryKey, Base):
    __tablename__ = "candidate_screenings"
    __table_args__ = (
        CheckConstraint(f"outcome {_in(('proceed', 'hold', 'not_proceed'))}", name="outcome_valid"),
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating_range"),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidate_applications.id", ondelete="CASCADE"),
                                                      index=True)
    recruiter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    questions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)  # [{question, answer}]
    rating: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(20))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApprovalRequest(UUIDPrimaryKey, Base):
    """One inbox for manager decisions. The requester can never decide their own request."""

    __tablename__ = "approval_requests"
    __table_args__ = (
        CheckConstraint(f"kind {_in(APPROVAL_KINDS)}", name="kind_valid"),
        CheckConstraint(f"status {_in(APPROVAL_STATUSES)}", name="status_valid"),
        Index("ix_approval_requests_status", "status", "created_at"),
    )

    kind: Mapped[str] = mapped_column(String(30))
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidate_applications.id", ondelete="CASCADE"),
                                                      index=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column()  # submission or offer
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    note: Mapped[str | None] = mapped_column(String(1000))
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decision_note: Mapped[str | None] = mapped_column(String(1000))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClientSubmission(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "client_submissions"
    __table_args__ = (CheckConstraint(f"status {_in(SUBMISSION_STATUSES)}", name="status_valid"),)

    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidate_applications.id", ondelete="CASCADE"),
                                                      index=True)
    client_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("client_contacts.id", ondelete="SET NULL"))
    resume_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("candidate_resumes.id", ondelete="SET NULL"))
    profile_summary: Mapped[str] = mapped_column(Text)
    include_ctc: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    delivery: Mapped[str] = mapped_column(String(20), default="email", server_default="email")  # email | manual
    status: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft")
    message_id: Mapped[str | None] = mapped_column(String(300))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    client_feedback: Mapped[str | None] = mapped_column(Text)
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Interview(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "interviews"
    __table_args__ = (
        CheckConstraint(f"round_type {_in(ROUND_TYPES)}", name="round_type_valid"),
        CheckConstraint(f"mode {_in(MODES)}", name="mode_valid"),
        CheckConstraint(f"status {_in(INTERVIEW_STATUSES)}", name="status_valid"),
        CheckConstraint("ends_at > starts_at", name="ends_after_start"),
        Index("ix_interviews_starts_at", "starts_at"),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidate_applications.id", ondelete="CASCADE"),
                                                      index=True)
    round_no: Mapped[int] = mapped_column(Integer)
    round_type: Mapped[str] = mapped_column(String(20))
    mode: Mapped[str] = mapped_column(String(20))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    location: Mapped[str | None] = mapped_column(String(500))  # meeting link or venue
    interviewers: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)  # [{user_id?, name, email?}]
    status: Mapped[str] = mapped_column(String(20), default="scheduled", server_default="scheduled")
    invite_uid: Mapped[str] = mapped_column(String(200))
    invite_sequence: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    @property
    def internal_user_ids(self) -> set[uuid.UUID]:
        """Interviewers who are LeadIC users (client interviewers have no account)."""
        out = set()
        for i in self.interviewers:
            try:
                out.add(uuid.UUID(str(i["user_id"])))
            except (KeyError, ValueError):
                continue
        return out


class InterviewFeedback(UUIDPrimaryKey, Base):
    __tablename__ = "interview_feedback"
    __table_args__ = (CheckConstraint(f"recommendation {_in(RECOMMENDATIONS)}", name="recommendation_valid"),)

    interview_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interviews.id", ondelete="CASCADE"), index=True)
    interviewer_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    interviewer_name: Mapped[str] = mapped_column(String(200))
    ratings: Mapped[dict[str, int]] = mapped_column(JSONB)
    recommendation: Mapped[str] = mapped_column(String(20))
    comments: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Offer(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "offers"
    __table_args__ = (
        CheckConstraint(f"status {_in(OFFER_STATUSES)}", name="status_valid"),
        CheckConstraint("offered_ctc > 0", name="offered_ctc_positive"),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidate_applications.id", ondelete="CASCADE"),
                                                      index=True)
    designation: Mapped[str] = mapped_column(String(200))
    offered_ctc: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    expected_ctc: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))  # snapshot at offer time
    joining_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft")
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decline_reason: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class JoiningRecord(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "joining_records"
    __table_args__ = (
        CheckConstraint(f"status {_in(JOINING_STATUSES)}", name="status_valid"),
        UniqueConstraint("offer_id", name="uq_joining_records_offer_id"),
    )

    offer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offers.id", ondelete="CASCADE"))
    expected_on: Mapped[date | None] = mapped_column(Date)
    joined_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="awaiting", server_default="awaiting")
    note: Mapped[str | None] = mapped_column(String(500))
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
