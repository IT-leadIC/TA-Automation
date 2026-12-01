"""Candidate communication: personal mailboxes, templates and the message outbox (ADR-011, ADR-014)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPrimaryKey

CHANNELS = ("email", "whatsapp", "linkedin", "phone")
PURPOSES = ("outreach", "screening_invite", "interview_invite", "follow_up", "update", "other")
STATUSES = ("draft", "pending_approval", "rejected", "queued", "sending", "sent", "failed", "cancelled", "logged",
            "received")
SECURITY = ("ssl", "starttls")


class Mailbox(UUIDPrimaryKey, Timestamps, Base):
    """A recruiter's own mailbox (GoDaddy SMTP + IMAP). The password is an app password,
    encrypted with the application keyring and never returned by the API."""

    __tablename__ = "mailboxes"
    __table_args__ = (
        CheckConstraint(f"smtp_security IN {SECURITY!r}", name="smtp_security_valid"),
        CheckConstraint("status IN ('unverified', 'ok', 'failed')", name="status_valid"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    email: Mapped[str] = mapped_column(String(254))
    display_name: Mapped[str] = mapped_column(String(200))
    smtp_host: Mapped[str] = mapped_column(String(200))
    smtp_port: Mapped[int] = mapped_column(Integer)
    smtp_security: Mapped[str] = mapped_column(String(10))
    imap_host: Mapped[str | None] = mapped_column(String(200))
    imap_port: Mapped[int | None] = mapped_column(Integer)
    username: Mapped[str] = mapped_column(String(254))
    password_enc: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(20), default="unverified", server_default="unverified")
    last_error: Mapped[str | None] = mapped_column(String(300))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    imap_uidvalidity: Mapped[int | None] = mapped_column(BigInteger)
    imap_last_uid: Mapped[int | None] = mapped_column(BigInteger)
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CommunicationTemplate(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "communication_templates"
    __table_args__ = (
        CheckConstraint(f"channel IN {CHANNELS!r}", name="channel_valid"),
        CheckConstraint(f"purpose IN {PURPOSES!r}", name="purpose_valid"),
        CheckConstraint("status IN ('active', 'archived')", name="status_valid"),
    )

    name: Mapped[str] = mapped_column(String(120))
    channel: Mapped[str] = mapped_column(String(20))
    purpose: Mapped[str] = mapped_column(String(30))
    subject: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Communication(UUIDPrimaryKey, Base):
    """One message, outbound or inbound, on any channel.

    Outbox (ADR-011): draft -> [pending_approval -> approved] -> queued -> sending -> sent | failed.
    The sender only picks ``queued`` rows, so nothing is sent without passing the server-side checks
    and approval. Manual channels (WhatsApp click-to-chat, LinkedIn, phone) are ``logged``."""

    __tablename__ = "communications"
    __table_args__ = (
        CheckConstraint(f"channel IN {CHANNELS!r}", name="channel_valid"),
        CheckConstraint(f"purpose IN {PURPOSES!r}", name="purpose_valid"),
        CheckConstraint(f"status IN {STATUSES!r}", name="status_valid"),
        CheckConstraint("direction IN ('outbound', 'inbound')", name="direction_valid"),
        Index("ix_communications_candidate", "candidate_id", "created_at"),
        Index("ix_communications_due", "status", "scheduled_for"),
        Index("ix_communications_message_id", "message_id"),
    )

    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("job_requirements.id", ondelete="SET NULL"))
    template_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("communication_templates.id", ondelete="SET NULL"))
    channel: Mapped[str] = mapped_column(String(20))
    direction: Mapped[str] = mapped_column(String(10), default="outbound", server_default="outbound")
    purpose: Mapped[str] = mapped_column(String(30), default="other", server_default="other")
    status: Mapped[str] = mapped_column(String(20))
    subject: Mapped[str | None] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    ai_drafted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    to_address: Mapped[str | None] = mapped_column(String(254))
    from_address: Mapped[str | None] = mapped_column(String(254))
    mailbox_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mailboxes.id", ondelete="SET NULL"))
    invite: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    message_id: Mapped[str | None] = mapped_column(String(300))
    in_reply_to: Mapped[str | None] = mapped_column(String(300))
    thread_key: Mapped[str | None] = mapped_column(String(300))
    opt_out: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    bulk_batch_id: Mapped[uuid.UUID | None] = mapped_column(index=True)  # bulk messages need approval
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(String(500))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
