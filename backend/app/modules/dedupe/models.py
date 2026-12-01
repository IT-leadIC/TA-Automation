"""Duplicate review cases and merge history (docs/02 section D)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPrimaryKey

CLASSIFICATIONS = ("exact", "high", "medium", "low")
CASE_STATUSES = ("open", "investigating", "kept_separate", "merged", "superseded")
OPEN_STATUSES = ("open", "investigating")


class DuplicateReviewCase(UUIDPrimaryKey, Timestamps, Base):
    """A possible duplicate pair. One row per pair, ever: a "keep separate" decision is remembered
    and the pair is never flagged again."""

    __tablename__ = "duplicate_review_cases"
    __table_args__ = (
        CheckConstraint(f"classification IN {CLASSIFICATIONS!r}", name="classification_valid"),
        CheckConstraint(f"status IN {CASE_STATUSES!r}", name="status_valid"),
        CheckConstraint("candidate_a_id <> candidate_b_id", name="distinct_candidates"),
        Index("uq_duplicate_review_cases_pair", text("LEAST(candidate_a_id, candidate_b_id)"),
              text("GREATEST(candidate_a_id, candidate_b_id)"), unique=True),
        Index("ix_duplicate_review_cases_open", "status", "classification",
              postgresql_where=text("status IN ('open', 'investigating')")),
        Index("ix_duplicate_review_cases_b", "candidate_b_id"),
    )

    candidate_a_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"), index=True)
    candidate_b_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    classification: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), default="open", server_default="open")
    review_note: Mapped[str | None] = mapped_column(String(1000))
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CandidateMergeHistory(UUIDPrimaryKey, Base):
    """Everything needed to explain and reverse a merge.

    ``master_snapshot`` / ``merged_snapshot`` hold both profiles as they were (personal data:
    covered by the retention and erasure workflows in Phase 12, never copied to the audit log).
    ``moved`` lists, per table, the row ids that moved from the merged profile to the master.
    """

    __tablename__ = "candidate_merge_history"

    master_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="RESTRICT"), index=True)
    merged_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="RESTRICT"), index=True)
    case_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("duplicate_review_cases.id", ondelete="SET NULL"))
    master_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    merged_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    field_choices: Mapped[dict[str, Any]] = mapped_column(JSONB)
    moved: Mapped[dict[str, Any]] = mapped_column(JSONB)
    conflicts: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    note: Mapped[str | None] = mapped_column(String(1000))
    master_version_after: Mapped[int] = mapped_column(Integer)
    merged_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    merged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    unmerged_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    unmerged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
