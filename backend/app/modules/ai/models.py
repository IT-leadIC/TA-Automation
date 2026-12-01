"""AI call records and scoring profiles (docs/02 section F)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, UUIDPrimaryKey


class AIAnalysisResult(UUIDPrimaryKey, Base):
    """One AI call. The redacted input is NOT stored, only its SHA-256, so the record proves what
    was sent without keeping another copy of the text."""

    __tablename__ = "ai_analysis_results"
    __table_args__ = (
        CheckConstraint("status IN ('success', 'refused', 'error')", name="status_valid"),
        Index("ix_ai_analysis_results_entity", "entity_type", "entity_id", "created_at"),
        Index("ix_ai_analysis_results_month", "created_at"),
    )

    task: Mapped[str] = mapped_column(String(40))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[uuid.UUID]
    related_id: Mapped[uuid.UUID | None]  # e.g. the requirement for a match explanation
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(60))
    prompt_version: Mapped[str] = mapped_column(String(40))
    input_sha256: Mapped[bytes] = mapped_column(LargeBinary(32))
    redactions: Mapped[dict[str, Any]] = mapped_column(JSONB)
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20))
    error_code: Mapped[str | None] = mapped_column(String(40))
    tokens_in: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    tokens_out: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=0, server_default="0")
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ScoringProfile(UUIDPrimaryKey, Base):
    """Match-score weights. Changing them adds a new version (old scores stay explainable)."""

    __tablename__ = "scoring_profiles"
    __table_args__ = (
        Index("uq_scoring_profiles_default", "is_default", unique=True, postgresql_where="is_default"),
    )

    version: Mapped[int] = mapped_column(Integer)
    weights: Mapped[dict[str, Any]] = mapped_column(JSONB)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
