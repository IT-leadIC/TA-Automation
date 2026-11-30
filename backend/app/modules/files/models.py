"""Stored documents (docs/02 section C: stored_files)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, LargeBinary, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, UUIDPrimaryKey

SCAN_STATUSES = ("clean", "infected", "not_scanned", "error")


class StoredFile(UUIDPrimaryKey, Base):
    """Metadata for a file kept in document storage. The bytes live in storage under
    ``storage_key`` (random, never derived from the user's file name)."""

    __tablename__ = "stored_files"
    __table_args__ = (
        CheckConstraint(f"scan_status IN {SCAN_STATUSES!r}", name="scan_status_valid"),
        CheckConstraint("size_bytes >= 0", name="size_nonneg"),
    )

    storage_key: Mapped[str] = mapped_column(String(80), unique=True)
    original_name: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[bytes] = mapped_column(LargeBinary(32), index=True)
    scan_status: Mapped[str] = mapped_column(String(20))
    scan_detail: Mapped[str | None] = mapped_column(String(200))
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
