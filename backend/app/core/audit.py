"""Append-only audit trail writer.

Callers pass only non-secret, minimal fields in ``before``/``after``. Password hashes,
tokens and MFA secrets must never be logged; ``_FORBIDDEN_KEYS`` enforces that.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session as DbSession

from app.core.logging import correlation_id_var
from app.modules.identity.models import AuditLog

_FORBIDDEN_KEYS = frozenset(
    {"password", "password_hash", "token", "token_hash", "mfa_secret", "mfa_secret_enc", "code", "secret"}
)


def _check(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    if payload is None:
        return None
    leaked = _FORBIDDEN_KEYS & set(payload)
    if leaked:
        raise ValueError(f"audit payload must not contain secrets: {sorted(leaked)}")
    return payload


def record(
    db: DbSession,
    action: str,
    *,
    actor_id: uuid.UUID | None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    ip: str | None = None,
) -> AuditLog:
    """Add an audit row to the current transaction (committed with the change it describes)."""
    entry = AuditLog(
        action=action,
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=entity_id,
        before=_check(before),
        after=_check(after),
        ip=ip,
        correlation_id=correlation_id_var.get(),
    )
    db.add(entry)
    return entry
