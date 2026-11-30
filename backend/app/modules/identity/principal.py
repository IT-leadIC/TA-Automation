"""The authenticated caller."""

from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: uuid.UUID
    session_id: uuid.UUID
    email: str
    full_name: str
    stage: str  # 'mfa_pending' | 'mfa_enrol' | 'active'
    roles: frozenset[str]
    permissions: frozenset[str]
    must_change_password: bool
    ip: str | None = None
    mfa_enabled: bool = False

    def can(self, code: str) -> bool:
        return code in self.permissions
