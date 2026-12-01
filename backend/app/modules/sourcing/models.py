"""Sourcing: connector settings, sourcing runs and imports (docs/02 section C, docs/03)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, UUIDPrimaryKey

CONNECTORS = ("naukri", "linkedin", "weekday")
MODES = ("disabled", "assisted", "mock", "live")
BATCH_KINDS = ("spreadsheet", "resumes", "connector")
BATCH_STATUSES = ("pending", "processing", "done", "cancelled")
OUTCOMES = ("created", "attached", "flagged", "rejected", "skipped")


class IntegrationConfiguration(Base):
    """How each external platform is used. ``live`` is accepted only for a connector whose
    implementation exists (written from the platform's official documentation, ADR-010)."""

    __tablename__ = "integration_configurations"
    __table_args__ = (CheckConstraint(f"mode IN {MODES!r}", name="mode_valid"),)

    key: Mapped[str] = mapped_column(String(30), primary_key=True)
    mode: Mapped[str] = mapped_column(String(20))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SourcingRun(UUIDPrimaryKey, Base):
    """One search for a requirement on one platform: the query used and what came of it."""

    __tablename__ = "sourcing_runs"
    __table_args__ = (CheckConstraint(f"mode IN {MODES!r}", name="mode_valid"),)

    requirement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_requirements.id", ondelete="CASCADE"),
                                                      index=True)
    source: Mapped[str] = mapped_column(String(20))
    mode: Mapped[str] = mapped_column(String(20))
    query: Mapped[str] = mapped_column(Text)
    filters: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    results_found: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ImportBatch(UUIDPrimaryKey, Base):
    """A spreadsheet, a set of resumes or connector results, imported row by row.

    Rows wait as ``pending`` until the user confirms the mapping and their right to use the data.
    Raw row data is deleted once a row is processed; only the outcome is kept."""

    __tablename__ = "import_batches"
    __table_args__ = (
        CheckConstraint(f"kind IN {BATCH_KINDS!r}", name="kind_valid"),
        CheckConstraint(f"status IN {BATCH_STATUSES!r}", name="status_valid"),
        Index("ix_import_batches_created_by", "created_by", "created_at"),
    )

    kind: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    file_name: Mapped[str | None] = mapped_column(String(200))
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("job_requirements.id", ondelete="SET NULL"), index=True)
    sourcing_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("sourcing_runs.id", ondelete="SET NULL"))
    add_to_pipeline: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    headers: Mapped[list[str]] = mapped_column(JSONB, default=list)
    mapping: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    rows_total: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    entitlement_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImportRow(UUIDPrimaryKey, Base):
    __tablename__ = "import_rows"
    __table_args__ = (
        CheckConstraint(f"outcome IS NULL OR outcome IN {OUTCOMES!r}", name="outcome_valid"),
        Index("ix_import_rows_batch", "batch_id", "row_number"),
    )

    batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("import_batches.id", ondelete="CASCADE"))
    row_number: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # cleared after processing
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_files.id", ondelete="SET NULL"))
    outcome: Mapped[str | None] = mapped_column(String(20))
    message: Mapped[str | None] = mapped_column(String(300))
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("candidates.id", ondelete="SET NULL"))
    added_to_pipeline: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
