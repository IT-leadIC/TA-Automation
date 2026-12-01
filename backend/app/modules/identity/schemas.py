"""API request/response models for identity endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

RoleName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{2,29}$")]  # built-in or custom role code


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LoginIn(_In):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class StageOut(BaseModel):
    stage: str


class MfaVerifyIn(_In):
    code: str | None = Field(None, max_length=10)
    recovery_code: str | None = Field(None, max_length=20)

    @model_validator(mode="after")
    def _one_of(self) -> MfaVerifyIn:
        if bool(self.code) == bool(self.recovery_code):
            raise ValueError("provide either code or recovery_code")
        return self


class MfaEnrolStartOut(BaseModel):
    secret: str
    otpauth_uri: str


class MfaEnrolConfirmIn(_In):
    code: str = Field(min_length=6, max_length=10)


class MfaEnrolConfirmOut(BaseModel):
    stage: str
    recovery_codes: list[str]


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    stage: str
    roles: list[str]
    permissions: list[str]
    must_change_password: bool
    mfa_enabled: bool


class PasswordChangeIn(_In):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class PasswordForgotIn(_In):
    email: EmailStr


class PasswordResetIn(_In):
    token: str = Field(min_length=20, max_length=100)
    new_password: str = Field(min_length=1, max_length=256)


class PasswordPolicyOut(BaseModel):
    min_length: int


# --- admin -----------------------------------------------------------------------------
class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    is_active: bool
    roles: list[str]
    mfa_enabled: bool
    invited_pending: bool
    last_login_at: datetime | None
    created_at: datetime


class UserCreateIn(_In):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    roles: list[RoleName] = Field(min_length=1)


class UserUpdateIn(_In):
    full_name: str | None = Field(None, min_length=2, max_length=200)
    roles: list[RoleName] | None = Field(None, min_length=1)
    is_active: bool | None = None


class SessionOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime
    ip: str | None
    user_agent: str | None


class RoleOut(BaseModel):
    code: str
    name: str
    is_system: bool
    permissions: list[str]


class PermissionOut(BaseModel):
    code: str
    description: str


class AuditOut(BaseModel):
    id: uuid.UUID
    at: datetime
    actor_id: uuid.UUID | None
    actor_email: str | None
    action: str
    entity_type: str | None
    entity_id: uuid.UUID | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    ip: str | None
    correlation_id: str | None


class AuditPageOut(BaseModel):
    items: list[AuditOut]
    next_cursor: uuid.UUID | None
