"""Housekeeping jobs (idempotent: safe to run twice or to retry)."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, cast

from sqlalchemy import delete, or_, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session as DbSession

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.db import get_engine
from app.modules.files.models import StoredFile
from app.modules.files.storage import Storage, get_storage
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


# A file is written to storage before its database row is committed; if the request then fails,
# the file is left behind with no row. The grace period protects uploads still in progress.
ORPHAN_GRACE = timedelta(hours=24)


def purge_orphan_files(db: DbSession, storage: Storage) -> int:
    known = set(db.scalars(select(StoredFile.storage_key)))
    removed = 0
    for key in list(storage.keys_older_than(ORPHAN_GRACE.total_seconds())):
        if key not in known:
            storage.delete(key)
            removed += 1
    return removed


@celery_app.task(name="housekeeping.purge_orphan_files")  # type: ignore[untyped-decorator]
def purge_orphan_files_task() -> int:
    with DbSession(get_engine()) as db:
        removed = purge_orphan_files(db, get_storage())
    log.info("removed %d orphaned document files", removed)
    return removed


@celery_app.task(name="ingest.rescan_recent_duplicates")  # type: ignore[untyped-decorator]
def rescan_recent_duplicates_task() -> int:
    """Nightly safety net: rescan profiles changed in the last two days (catches scans that failed
    during a save, and pairs that only became similar after both were edited)."""
    from app.modules.dedupe.service import rescan_recent

    with DbSession(get_engine()) as db:
        count = rescan_recent(db, hours=48)
    log.info("duplicate rescan covered %d candidates", count)
    return count
