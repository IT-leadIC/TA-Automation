"""Candidate email jobs (idempotent: rows are locked, sent rows are never picked again)."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session as DbSession

from app.core.db import get_engine
from app.modules.comms import service
from app.modules.comms.transport import get_transport
from app.workers.celery_app import celery_app

log = logging.getLogger(__name__)


@celery_app.task(name="comms.deliver_due")  # type: ignore[untyped-decorator]
def deliver_due_task() -> int:
    with DbSession(get_engine()) as db:
        sent = service.deliver_due(db, get_transport(), limit=50)
    if sent:
        log.info("sent %d queued candidate emails", sent)
    return sent


@celery_app.task(name="comms.poll_replies")  # type: ignore[untyped-decorator]
def poll_replies_task() -> int:
    with DbSession(get_engine()) as db:
        stored = service.poll_replies(db, get_transport())
    if stored:
        log.info("stored %d candidate replies", stored)
    return stored
