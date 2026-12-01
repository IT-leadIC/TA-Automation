"""Security and data-protection settings an administrator controls."""

from __future__ import annotations

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.modules.identity.models import SystemSetting
from app.modules.identity.principal import Principal

KEY = "security"


class SecuritySettings(BaseModel):
    mfa_for_everyone: bool = False  # admins and managers always need it; this adds every other role
    dsr_due_days: int = Field(30, ge=1, le=90)  # target time to answer a data-subject request
    retention_enabled: bool = False  # LeadIC keeps data without a time limit (ADR-026); reply window 30 days
    retention_inactive_months: int = Field(24, ge=6, le=120)
    retention_grace_days: int = Field(30, ge=7, le=180)


def load(db: DbSession) -> SecuritySettings:
    row = db.get(SystemSetting, KEY)
    return SecuritySettings.model_validate(row.value) if row else SecuritySettings()


def save(db: DbSession, actor: Principal, s: SecuritySettings) -> SecuritySettings:
    row = db.get(SystemSetting, KEY)
    if row is None:
        db.add(SystemSetting(key=KEY, value=s.model_dump(), updated_by=actor.user_id))
    else:
        row.value, row.updated_by = s.model_dump(), actor.user_id
    audit.record(db, "security.settings_changed", actor_id=actor.user_id, entity_type="settings",
                 after=s.model_dump(), ip=actor.ip)
    db.commit()
    return s
