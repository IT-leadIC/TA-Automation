"""Candidate communication: mailboxes, templates, messages.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TSTZ = sa.DateTime(timezone=True)
CHANNELS = "('email', 'whatsapp', 'linkedin', 'phone')"
PURPOSES = "('outreach', 'screening_invite', 'interview_invite', 'follow_up', 'update', 'other')"
STATUSES = ("('draft', 'pending_approval', 'rejected', 'queued', 'sending', 'sent', 'failed', 'cancelled', "
            "'logged', 'received')")


def _stamps() -> list[sa.Column]:  # type: ignore[type-arg]
    return [sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", TSTZ, server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    t = "mailboxes"
    op.create_table(
        t,
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("smtp_host", sa.String(200), nullable=False),
        sa.Column("smtp_port", sa.Integer(), nullable=False),
        sa.Column("smtp_security", sa.String(10), nullable=False),
        sa.Column("imap_host", sa.String(200), nullable=True),
        sa.Column("imap_port", sa.Integer(), nullable=True),
        sa.Column("username", sa.String(254), nullable=False),
        sa.Column("password_enc", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.String(20), server_default="unverified", nullable=False),
        sa.Column("last_error", sa.String(300), nullable=True),
        sa.Column("verified_at", TSTZ, nullable=True),
        sa.Column("imap_uidvalidity", sa.BigInteger(), nullable=True),
        sa.Column("imap_last_uid", sa.BigInteger(), nullable=True),
        sa.Column("last_polled_at", TSTZ, nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_stamps(),
        sa.CheckConstraint("smtp_security IN ('ssl', 'starttls')", name=op.f("ck_mailboxes_smtp_security_valid")),
        sa.CheckConstraint("status IN ('unverified', 'ok', 'failed')", name=op.f("ck_mailboxes_status_valid")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_mailboxes_user_id_users"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mailboxes")),
        sa.UniqueConstraint("user_id", name=op.f("uq_mailboxes_user_id")),
    )

    t = "communication_templates"
    op.create_table(
        t,
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("purpose", sa.String(30), nullable=False),
        sa.Column("subject", sa.String(200), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), server_default="active", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_stamps(),
        sa.CheckConstraint(f"channel IN {CHANNELS}", name=op.f("ck_communication_templates_channel_valid")),
        sa.CheckConstraint(f"purpose IN {PURPOSES}", name=op.f("ck_communication_templates_purpose_valid")),
        sa.CheckConstraint("status IN ('active', 'archived')", name=op.f("ck_communication_templates_status_valid")),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_communication_templates_created_by_users"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], name=op.f("fk_communication_templates_updated_by_users"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_communication_templates")),
    )

    t = "communications"
    op.create_table(
        t,
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("requirement_id", sa.Uuid(), nullable=True),
        sa.Column("template_id", sa.Uuid(), nullable=True),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("direction", sa.String(10), server_default="outbound", nullable=False),
        sa.Column("purpose", sa.String(30), server_default="other", nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("subject", sa.String(300), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("ai_drafted", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("to_address", sa.String(254), nullable=True),
        sa.Column("from_address", sa.String(254), nullable=True),
        sa.Column("mailbox_id", sa.Uuid(), nullable=True),
        sa.Column("invite", pg.JSONB(), nullable=True),
        sa.Column("message_id", sa.String(300), nullable=True),
        sa.Column("in_reply_to", sa.String(300), nullable=True),
        sa.Column("thread_key", sa.String(300), nullable=True),
        sa.Column("opt_out", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("scheduled_for", TSTZ, nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("submitted_at", TSTZ, nullable=True),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column("approved_at", TSTZ, nullable=True),
        sa.Column("review_note", sa.String(500), nullable=True),
        sa.Column("sent_at", TSTZ, nullable=True),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(f"channel IN {CHANNELS}", name=op.f("ck_communications_channel_valid")),
        sa.CheckConstraint(f"purpose IN {PURPOSES}", name=op.f("ck_communications_purpose_valid")),
        sa.CheckConstraint(f"status IN {STATUSES}", name=op.f("ck_communications_status_valid")),
        sa.CheckConstraint("direction IN ('outbound', 'inbound')", name=op.f("ck_communications_direction_valid")),
        sa.ForeignKeyConstraint(["candidate_id"], ["candidates.id"], name=op.f("fk_communications_candidate_id_candidates"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requirement_id"], ["job_requirements.id"],
                                name=op.f("fk_communications_requirement_id_job_requirements"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["template_id"], ["communication_templates.id"],
                                name=op.f("fk_communications_template_id_communication_templates"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["mailbox_id"], ["mailboxes.id"], name=op.f("fk_communications_mailbox_id_mailboxes"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_communications_created_by_users"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"], name=op.f("fk_communications_approved_by_users"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_communications")),
    )
    op.create_index("ix_communications_candidate", t, ["candidate_id", "created_at"])
    op.create_index("ix_communications_due", t, ["status", "scheduled_for"])
    op.create_index("ix_communications_message_id", t, ["message_id"])


def downgrade() -> None:
    op.drop_table("communications")
    op.drop_table("communication_templates")
    op.drop_table("mailboxes")
