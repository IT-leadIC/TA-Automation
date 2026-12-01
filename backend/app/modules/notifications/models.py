"""Staff notifications and each person's choices (docs/02 section F)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, UUIDPrimaryKey

EMAIL_STATES = ("none", "pending", "sent", "failed")


class Notification(UUIDPrimaryKey, Base):
    """One notice for one person. ``dedupe_key`` makes every producer idempotent: the same event or
    reminder never notifies the same person twice, however often the scan runs."""

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(f"email_state IN {EMAIL_STATES!r}", name="email_state_valid"),
        UniqueConstraint("user_id", "dedupe_key", name="uq_notifications_user_key"),
        Index("ix_notifications_user_created", "user_id", "created_at"),
        Index("ix_notifications_email_pending", "email_state", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(String(300))  # an app path such as /requirements/<id>
    dedupe_key: Mapped[str] = mapped_column(String(200))
    in_app: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_state: Mapped[str] = mapped_column(String(10), default="none", server_default="none")
    email_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationPreference(Base):
    """A person's choice for one type. No row means the defaults: in-app on, email on where approved."""

    __tablename__ = "notification_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    type: Mapped[str] = mapped_column(String(40), primary_key=True)
    in_app: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    email: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
