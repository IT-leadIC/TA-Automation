"""Job requirements, their skills, recruiter assignments, documents and status history."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, Timestamps, UUIDPrimaryKey
from app.modules.clients.models import Client
from app.modules.files.models import StoredFile
from app.modules.taxonomy.models import Skill

STATUSES = ("draft", "active", "on_hold", "closed", "cancelled")
PRIORITIES = ("low", "medium", "high", "critical")
WORK_MODES = ("onsite", "hybrid", "remote")
EMPLOYMENT_TYPES = ("full_time", "contract", "contract_to_hire")


class JobRequirement(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "job_requirements"
    __table_args__ = (
        CheckConstraint(f"status IN {STATUSES!r}", name="status_valid"),
        CheckConstraint(f"priority IN {PRIORITIES!r}", name="priority_valid"),
        CheckConstraint(f"work_mode IN {WORK_MODES!r}", name="work_mode_valid"),
        CheckConstraint(f"employment_type IN {EMPLOYMENT_TYPES!r}", name="employment_type_valid"),
        CheckConstraint("exp_min IS NULL OR exp_max IS NULL OR exp_min <= exp_max", name="exp_range"),
        CheckConstraint("ctc_min IS NULL OR ctc_max IS NULL OR ctc_min <= ctc_max", name="ctc_range"),
        CheckConstraint("vacancies >= 1", name="vacancies_positive"),
        Index("ix_job_requirements_status_client", "status", "client_id"),
    )

    code: Mapped[str] = mapped_column(String(20), unique=True)  # REQ-2026-0042
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id", ondelete="RESTRICT"))
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft")
    priority: Mapped[str] = mapped_column(String(20), default="medium", server_default="medium")
    domain_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vlsi_domains.id", ondelete="RESTRICT"))
    subdomain_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vlsi_domains.id", ondelete="RESTRICT"))
    exp_min: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    exp_max: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    # Annual CTC in INR (whole rupees); currency kept for completeness.
    ctc_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 0))
    ctc_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 0))
    currency: Mapped[str] = mapped_column(String(3), default="INR", server_default="INR")
    locations: Mapped[list[str]] = mapped_column(ARRAY(String(100)), default=list, server_default="{}")
    work_mode: Mapped[str] = mapped_column(String(20), default="onsite", server_default="onsite")
    employment_type: Mapped[str] = mapped_column(String(20), default="full_time", server_default="full_time")
    vacancies: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    notice_max_days: Mapped[int | None] = mapped_column(Integer)
    education: Mapped[str | None] = mapped_column(String(300))
    deadline: Mapped[date | None] = mapped_column(Date)
    sourcing_target: Mapped[int | None] = mapped_column(Integer)
    jd_text: Mapped[str | None] = mapped_column(Text)
    internal_notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    activated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")

    client: Mapped[Client] = relationship(lazy="joined")
    skills: Mapped[list[RequirementSkill]] = relationship(lazy="selectin", cascade="all, delete-orphan")
    assignments: Mapped[list[RequirementAssignment]] = relationship(
        lazy="selectin", order_by="RequirementAssignment.assigned_at")


class RequirementSkill(Base):
    __tablename__ = "requirement_skills"
    __table_args__ = (
        CheckConstraint("importance IN ('mandatory','preferred')", name="importance_valid"),
        CheckConstraint("min_years IS NULL OR min_years >= 0", name="min_years_nonneg"),
    )

    requirement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("job_requirements.id", ondelete="CASCADE"), primary_key=True)
    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id", ondelete="RESTRICT"), primary_key=True,
                                                index=True)
    importance: Mapped[str] = mapped_column(String(20))
    min_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))

    skill: Mapped[Skill] = relationship(lazy="joined")


class RequirementAssignment(UUIDPrimaryKey, Base):
    """A recruiter working on a requirement. Unassigning sets unassigned_at (history is kept)."""

    __tablename__ = "requirement_assignments"
    __table_args__ = (
        # At most one CURRENT assignment per recruiter and requirement.
        Index("uq_requirement_assignments_current", "requirement_id", "recruiter_id", unique=True,
              postgresql_where="unassigned_at IS NULL"),
        Index("ix_requirement_assignments_recruiter_current", "recruiter_id",
              postgresql_where="unassigned_at IS NULL"),
        CheckConstraint("sourcing_target IS NULL OR sourcing_target >= 0", name="sourcing_target_nonneg"),
        CheckConstraint("submission_target IS NULL OR submission_target >= 0", name="submission_target_nonneg"),
    )

    requirement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_requirements.id", ondelete="CASCADE"))
    recruiter_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    is_lead: Mapped[bool] = mapped_column(default=False, server_default="false")
    sourcing_target: Mapped[int | None] = mapped_column(Integer)
    submission_target: Mapped[int | None] = mapped_column(Integer)
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    unassigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unassigned_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RequirementDocument(UUIDPrimaryKey, Base):
    __tablename__ = "requirement_documents"

    requirement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_requirements.id", ondelete="CASCADE"),
                                                      index=True)
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stored_files.id", ondelete="RESTRICT"))
    kind: Mapped[str] = mapped_column(String(20), default="jd", server_default="jd")
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    file: Mapped[StoredFile] = relationship(lazy="joined")


class RequirementStatusHistory(UUIDPrimaryKey, Base):
    """Append-only record of status changes (requirement ageing and MIS reports)."""

    __tablename__ = "requirement_status_history"
    __table_args__ = (Index("ix_requirement_status_history_req", "requirement_id", "changed_at"),)

    requirement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_requirements.id", ondelete="CASCADE"))
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(500))
    changed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
