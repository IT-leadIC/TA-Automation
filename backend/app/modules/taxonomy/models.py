"""Shared vocabulary for requirements, resumes and matching (docs/02 section B)."""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, Timestamps, UUIDPrimaryKey

SKILL_CATEGORIES = ("skill", "tool", "language", "methodology", "protocol")


class VlsiDomain(UUIDPrimaryKey, Base):
    """A domain (parent_id NULL), e.g. Physical Design, or a subdomain under it, e.g. STA."""

    __tablename__ = "vlsi_domains"

    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vlsi_domains.id", ondelete="RESTRICT"))
    code: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class Skill(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "skills"
    __table_args__ = (
        CheckConstraint(f"category IN {SKILL_CATEGORIES!r}", name="category_valid"),
        # Case-insensitive uniqueness: "Primetime" and "PrimeTime" are the same skill.
        Index("uq_skills_name_lower", text("lower(name)"), unique=True),
    )

    name: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(20))
    vendor: Mapped[str | None] = mapped_column(String(60))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    aliases: Mapped[list[SkillAlias]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class SkillAlias(Base):
    """Another way people write the same skill ("PT" for PrimeTime). Stored lower-case."""

    __tablename__ = "skill_aliases"
    __table_args__ = (CheckConstraint("alias = lower(alias)", name="alias_lowercase"),)

    alias: Mapped[str] = mapped_column(String(100), primary_key=True)
    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), index=True)
