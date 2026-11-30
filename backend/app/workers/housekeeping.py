"""Housekeeping jobs (idempotent: safe to run twice or to retry)."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, cast

from sqlalchemy import delete, or_
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session as DbSession

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.db import get_engine
from app.modules.identity.models import PasswordResetToken, Session
from app.workers.celery_app import celery_app

log = logging.getLogger(__name__)

# Revoked/expired sessions are kept a while for the admin "recent sessions" view and
# incident investigation; the audit log keeps the permanent record of sign-ins.
SESSION_RETENTION = timedelta(days=30)
TOKEN_RETENTION = timedelta(days=7)


def purge_expired_auth_records(db: DbSession) -> dict[str, int]:
    now = utcnow()
    absolute = timedelta(hours=get_settings().session_absolute_hours)
    sessions = cast(CursorResult[Any], db.execute(
        delete(Session).where(
            or_(
                Session.revoked_at < now - SESSION_RETENTION,
                # never revoked but long past the absolute lifetime (user never came back)
                Session.created_at < now - absolute - SESSION_RETENTION,
            )
        )
    )).rowcount
    tokens = cast(CursorResult[Any], db.execute(
        delete(PasswordResetToken).where(PasswordResetToken.expires_at < now - TOKEN_RETENTION)
    )).rowcount
    db.commit()
    return {"sessions": sessions or 0, "tokens": tokens or 0}


@celery_app.task(name="housekeeping.purge_expired_auth_records")  # type: ignore[untyped-decorator]
def purge_expired_auth_records_task() -> dict[str, int]:
    with DbSession(get_engine()) as db:
        result = purge_expired_auth_records(db)
    log.info("purged expired auth records: %s", result)
    return result
