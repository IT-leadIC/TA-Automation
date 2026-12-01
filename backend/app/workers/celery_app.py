"""Celery application: background jobs and the beat schedule (docs/01 section 11).

Queues (separate worker pools so a slow AI backlog never delays notifications):
  default  - notifications, communications, reports, housekeeping
  ai       - Claude API calls (Phase 6), rate-limited
  ingest   - resume scanning/parsing/dedupe/embeddings (Phase 4+)

Run:  celery -A app.workers.celery_app worker -Q default   (and -Q ai / -Q ingest)
      celery -A app.workers.celery_app beat
"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings

_settings = get_settings()

celery_app = Celery(
    "leadic_recruit",
    broker=_settings.redis_url or "memory://",
    include=["app.workers.housekeeping", "app.workers.comms", "app.workers.notifications"],
)

celery_app.conf.update(
    task_default_queue="default",
    task_routes={
        "ai.*": {"queue": "ai"},
        "ingest.*": {"queue": "ingest"},
    },
    # Reliability: acknowledge after the task finishes, so a crashed worker's job is redelivered.
    # Every task must therefore be idempotent.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=15 * 60,
    task_soft_time_limit=14 * 60,
    # Results are written to the database by each task; Celery's result backend is not used.
    task_ignore_result=True,
    timezone="Asia/Kolkata",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "purge-expired-auth-records": {
            "task": "housekeeping.purge_expired_auth_records",
            "schedule": crontab(hour=2, minute=30),  # 02:30 IST, outside office hours
        },
        "purge-orphan-files": {
            "task": "housekeeping.purge_orphan_files",
            "schedule": crontab(hour=2, minute=45),
        },
        "send-due-messages": {
            "task": "comms.deliver_due",
            "schedule": 60.0,  # every minute: quiet-hours releases and retries
        },
        "read-replies": {
            "task": "comms.poll_replies",
            "schedule": 300.0,  # every 5 minutes
        },
        "send-notification-emails": {
            "task": "notifications.send_emails",
            "schedule": 60.0,
        },
        "scan-reminders": {
            "task": "notifications.scan",
            "schedule": 900.0,  # every 15 minutes; daily notes only from 09:00 IST
        },
        "purge-read-notifications": {
            "task": "notifications.purge_old",
            "schedule": crontab(hour=3, minute=15),
        },
        "rescan-duplicates": {
            "task": "ingest.rescan_recent_duplicates",
            "schedule": crontab(hour=3, minute=0),
        },
    },
)
