"""Candidate master profile and its parts (docs/02 section C).

The master profile describes the person. Requirement-specific state (stage, scores, feedback)
lives on ``candidate_applications`` in the pipeline module, never here.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, Timestamps, UUIDPrimaryKey
from app.modules.files.models import StoredFile
from app.modules.taxonomy.models import Skill

CANDIDATE_STATUSES = ("active", "merged", "anonymised")
AVAILABILITY = ("immediate", "serving_notice", "open", "not_looking", "unknown")
SOURCES = ("naukri", "linkedin", "weekday", "referral", "internal", "direct", "other")
IDENTIFIER_KINDS = ("email", "phone", "linkedin")
CONSENT_PURPOSES = ("recruitment", "talent_pool", "marketing")
CONSENT_CHANNELS = ("email", "phone", "whatsapp", "any")
CONSENT_STATES = ("granted", "withdrawn")


class Candidate(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "candidates"
    __table_args__ = (
        CheckConstraint(f"status IN {CANDIDATE_STATUSES!r}", name="status_valid"),
        CheckConstraint(f"availability IN {AVAILABILITY!r}", name="availability_valid"),
        CheckConstraint("total_exp_years IS NULL OR total_exp_years >= 0", name="total_exp_nonneg"),
        CheckConstraint("relevant_exp_years IS NULL OR relevant_exp_years >= 0", name="relevant_exp_nonneg"),
        CheckConstraint("notice_days IS NULL OR notice_days >= 0", name="notice_nonneg"),
        Index("ix_candidates_search_doc", "search_doc", postgresql_using="gin"),
        Index("ix_candidates_full_name_trgm", "full_name", postgresql_using="gin",
              postgresql_ops={"full_name": "gin_trgm_ops"}),
        Index("ix_candidates_active_domain", "domain_id", postgresql_where=text("status = 'active'")),
        Index("ix_candidates_owner", "owner_recruiter_id"),
    )

    code: Mapped[str] = mapped_column(String(20), unique=True)  # CAN-000123
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("candidates.id", ondelete="RESTRICT"))

    full_name: Mapped[str] = mapped_column(String(200))
    primary_email: Mapped[str | None] = mapped_column(String(254))
    primary_phone: Mapped[str | None] = mapped_column(String(20))  # E.164
    linkedin_url: Mapped[str | None] = mapped_column(String(300))
    current_location: Mapped[str | None] = mapped_column(String(120))
    preferred_locations: Mapped[list[str]] = mapped_column(ARRAY(String(100)), default=list, server_default="{}")

    total_exp_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    relevant_exp_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    current_employer: Mapped[str | None] = mapped_column(String(200))
    current_title: Mapped[str | None] = mapped_column(String(200))
    domain_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vlsi_domains.id", ondelete="RESTRICT"))
    subdomain_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vlsi_domains.id", ondelete="RESTRICT"))

    current_ctc: Mapped[Decimal | None] = mapped_column(Numeric(12, 0))
    expected_ctc: Mapped[Decimal | None] = mapped_column(Numeric(12, 0))
    notice_days: Mapped[int | None] = mapped_column(Integer)
    availability: Mapped[str] = mapped_column(String(20), default="unknown", server_default="unknown")

    summary: Mapped[str | None] = mapped_column(Text)
    owner_recruiter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    do_not_contact: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retention_notice_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # renewal asked (Phase 12)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # Maintained by the service (name, title, employer, skills, current resume text).
    search_doc: Mapped[str | None] = mapped_column(TSVECTOR, deferred=True)

    skills: Mapped[list[CandidateSkill]] = relationship(lazy="selectin", cascade="all, delete-orphan")
    employments: Mapped[list[CandidateEmployment]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="CandidateEmployment.sort_order")
    educations: Mapped[list[CandidateEducation]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="CandidateEducation.sort_order")


class CandidateIdentifier(UUIDPrimaryKey, Base):
    """Normalised email / phone / LinkedIn values used for duplicate detection.
    Deliberately NOT unique: possible duplicates must be stored until a person reviews them."""

    __tablename__ = "candidate_identifiers"
    __table_args__ = (
        CheckConstraint(f"kind IN {IDENTIFIER_KINDS!r}", name="kind_valid"),
        Index("ix_candidate_identifiers_lookup", "kind", "value"),
    )

    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    value: Mapped[str] = mapped_column(String(300))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class CandidateSource(UUIDPrimaryKey, Base):
    __tablename__ = "candidate_sources"
    __table_args__ = (CheckConstraint(f"source IN {SOURCES!r}", name="source_valid"),)

    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str | None] = mapped_column(String(120))
    external_url: Mapped[str | None] = mapped_column(String(500))
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("job_requirements.id", ondelete="SET NULL"))
    note: Mapped[str | None] = mapped_column(String(300))
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("import_batches.id", ondelete="SET NULL"))
    sourced_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    sourced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CandidateResume(UUIDPrimaryKey, Base):
    """Every uploaded version is kept; exactly one is current (used for search)."""

    __tablename__ = "candidate_resumes"
    __table_args__ = (
        Index("uq_candidate_resumes_current", "candidate_id", unique=True, postgresql_where=text("is_current")),
    )

    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"), index=True)
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stored_files.id", ondelete="RESTRICT"))
    version: Mapped[int] = mapped_column(Integer)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    extracted_text: Mapped[str | None] = mapped_column(Text, deferred=True)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    file: Mapped[StoredFile] = relationship(lazy="joined")


class CandidateSkill(Base):
    __tablename__ = "candidate_skills"
    __table_args__ = (
        CheckConstraint("years IS NULL OR years >= 0", name="years_nonneg"),
        CheckConstraint("evidence IN ('recruiter','resume','ai')", name="evidence_valid"),
    )

    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"), primary_key=True)
    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id", ondelete="RESTRICT"), primary_key=True,
                                                index=True)
    years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    evidence: Mapped[str] = mapped_column(String(20), default="recruiter", server_default="recruiter")

    skill: Mapped[Skill] = relationship(lazy="joined")


class CandidateEmployment(UUIDPrimaryKey, Base):
    __tablename__ = "candidate_employments"

    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"), index=True)
    employer: Mapped[str] = mapped_column(String(200))
    title: Mapped[str | None] = mapped_column(String(200))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    summary: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class CandidateEducation(UUIDPrimaryKey, Base):
    __tablename__ = "candidate_educations"

    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"), index=True)
    degree: Mapped[str] = mapped_column(String(120))
    specialisation: Mapped[str | None] = mapped_column(String(120))
    institute: Mapped[str | None] = mapped_column(String(200))
    grad_year: Mapped[int | None] = mapped_column(Integer)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class CandidateConsent(UUIDPrimaryKey, Base):
    """Append-only consent log; the latest record per purpose and channel is the current state."""

    __tablename__ = "candidate_consents"
    __table_args__ = (
        CheckConstraint(f"purpose IN {CONSENT_PURPOSES!r}", name="purpose_valid"),
        CheckConstraint(f"channel IN {CONSENT_CHANNELS!r}", name="channel_valid"),
        CheckConstraint(f"state IN {CONSENT_STATES!r}", name="state_valid"),
    )

    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(20))
    channel: Mapped[str] = mapped_column(String(20))
    state: Mapped[str] = mapped_column(String(20))
    evidence: Mapped[str | None] = mapped_column(String(500))
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CandidateNote(UUIDPrimaryKey, Base):
    __tablename__ = "candidate_notes"

    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"), index=True)
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("candidate_applications.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text)
    author_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ContactReveal(UUIDPrimaryKey, Base):
    """A user's audited, time-limited access to a candidate's masked contact details."""

    __tablename__ = "candidate_contact_reveals"
    __table_args__ = (Index("ix_candidate_contact_reveals_lookup", "candidate_id", "user_id", "revealed_at"),)

    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    reason: Mapped[str] = mapped_column(String(300))
    revealed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
