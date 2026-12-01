"""Staff notification jobs: email delivery, the reminder scan and clean-up (all idempotent)."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session as DbSession

from app.core.db import get_engine
from app.core.mailer import get_mailer
from app.modules.notifications import reminders, service
from app.workers.celery_app import celery_app

log = logging.getLogger(__name__)


@celery_app.task(name="notifications.send_emails")  # type: ignore[untyped-decorator]
def send_emails_task() -> int:
    with DbSession(get_engine()) as db:
        return service.send_emails(db, get_mailer())


@celery_app.task(name="notifications.scan")  # type: ignore[untyped-decorator]
def scan_task() -> dict[str, int]:
    with DbSession(get_engine()) as db:
        out = reminders.scan(db)
    if any(out.values()):
        log.info("reminders created: %s", out)
    return out


@celery_app.task(name="notifications.purge_old")  # type: ignore[untyped-decorator]
def purge_task() -> int:
    with DbSession(get_engine()) as db:
        return service.purge_old(db)
