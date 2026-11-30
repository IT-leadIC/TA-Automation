"""Recruitment pipeline: configurable stages, candidate-requirement applications, stage history.

One application per (candidate, requirement). A candidate can be rejected for one requirement
and shortlisted for another: each application has its own stage and history (docs/02 section E).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, Timestamps, UUIDPrimaryKey

STAGE_CATEGORIES = ("open", "active", "success", "closed_negative", "closed_neutral")
ORIGINS = ("sourced", "rediscovered", "referral", "applied", "added")


class PipelineStage(UUIDPrimaryKey, Base):
    __tablename__ = "pipeline_stages"
    __table_args__ = (CheckConstraint(f"category IN {STAGE_CATEGORIES!r}", name="category_valid"),)

    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    sort_order: Mapped[int] = mapped_column(Integer)
    category: Mapped[str] = mapped_column(String(20))
    # Moving INTO this stage needs this permission (e.g. client submission, offer release).
    required_permission: Mapped[str | None] = mapped_column(String(80))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class CandidateApplication(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "candidate_applications"
    __table_args__ = (
        CheckConstraint(f"origin IN {ORIGINS!r}", name="origin_valid"),
        Index("uq_candidate_applications_pair", "candidate_id", "requirement_id", unique=True),
        Index("ix_candidate_applications_requirement_stage", "requirement_id", "stage_id"),
        Index("ix_candidate_applications_recruiter_stage", "recruiter_id", "stage_id"),
    )

    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="RESTRICT"))
    requirement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_requirements.id", ondelete="RESTRICT"))
    stage_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pipeline_stages.id", ondelete="RESTRICT"))
    recruiter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    origin: Mapped[str] = mapped_column(String(20), default="added", server_default="added")
    match_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))  # Phase 6
    stage_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")

    stage: Mapped[PipelineStage] = relationship(lazy="joined")


class CandidateStatusHistory(UUIDPrimaryKey, Base):
    """Append-only stage changes per application (ageing, conversion and MIS reports)."""

    __tablename__ = "candidate_status_history"
    __table_args__ = (
        Index("ix_candidate_status_history_application", "application_id", "changed_at"),
        Index("ix_candidate_status_history_to_stage", "to_stage_id", "changed_at"),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidate_applications.id", ondelete="CASCADE"))
    from_stage_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("pipeline_stages.id", ondelete="RESTRICT"))
    to_stage_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pipeline_stages.id", ondelete="RESTRICT"))
    reason: Mapped[str | None] = mapped_column(String(500))
    changed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
