"""Data-subject requests (DPDP Act: access, correction, erasure, consent withdrawal, grievance)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPrimaryKey

DSR_KINDS = ("access", "correction", "erasure", "consent_withdrawal", "grievance")
DSR_STATUSES = ("open", "in_progress", "completed", "rejected")


class DataSubjectRequest(UUIDPrimaryKey, Timestamps, Base):
    """A request from a candidate about their own data, tracked to a due date. Details stay short and
    factual; the request itself is never copied into the audit log."""

    __tablename__ = "data_subject_requests"
    __table_args__ = (
        CheckConstraint(f"kind IN {DSR_KINDS!r}", name="kind_valid"),
        CheckConstraint(f"status IN {DSR_STATUSES!r}", name="status_valid"),
        Index("ix_data_subject_requests_status", "status", "due_on"),
    )

    candidate_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("candidates.id", ondelete="SET NULL"),
                                                          index=True)
    kind: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="open", server_default="open")
    received_on: Mapped[date] = mapped_column(Date)
    due_on: Mapped[date] = mapped_column(Date)
    channel: Mapped[str] = mapped_column(String(100))  # how it arrived, e.g. "email to careers@"
    details: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(Text)
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    closed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
