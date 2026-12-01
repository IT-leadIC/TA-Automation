"""Staff notifications (specification section 15, ADR-022).

Producers call :func:`notify` inside their own transaction (it never commits), so a notice exists
only if the change it describes was saved. Every notice carries a ``dedupe_key``; inserting the same
key for the same person again does nothing, which makes events and the reminder scan idempotent.

What a person receives: the type must be switched on by an administrator; in-app follows the
person's own choice; email needs both the administrator's approval for that type and the person's
choice. Notices never carry contact details or CTC, only names, titles and a link into the app.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.errors import NotFound
from app.core.ids import uuid7
from app.core.mailer import Mail, Mailer
from app.modules.identity.models import Permission, SystemSetting, User, role_permissions, user_roles
from app.modules.identity.principal import Principal
from app.modules.notifications.catalog import BY_CODE, CODES, TYPES
from app.modules.notifications.models import Notification, NotificationPreference

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
SETTINGS_KEY = "notifications"
MAX_EMAIL_ATTEMPTS = 3
KEEP_READ_FOR = timedelta(days=90)


# --- settings ---------------------------------------------------------------------------------
class TypeSetting(BaseModel):
    enabled: bool = True
    email: bool = False


def _default_types() -> dict[str, TypeSetting]:
    return {t.code: TypeSetting(enabled=True, email=t.email_default) for t in TYPES}


class NotificationSettings(BaseModel):
    types: dict[str, TypeSetting] = Field(default_factory=_default_types)
    interview_reminder_hours: int = Field(24, ge=1, le=168)
    candidate_interview_reminder: bool = True  # automation: prepare a reminder draft for the recruiter
    feedback_pending_hours: int = Field(24, ge=1, le=336)
    client_feedback_days: int = Field(5, ge=1, le=60)
    offer_followup_days: int = Field(3, ge=1, le=60)
    joining_reminder_days: int = Field(3, ge=0, le=60)
    deadline_warning_days: int = Field(3, ge=0, le=60)
    idle_days: int = Field(3, ge=1, le=60)

    @field_validator("types")
    @classmethod
    def _complete(cls, v: dict[str, TypeSetting]) -> dict[str, TypeSetting]:
        unknown = set(v) - set(CODES)
        if unknown:
            raise ValueError(f"unknown notification types: {sorted(unknown)}")
        return {**_default_types(), **v}


def load_settings(db: DbSession) -> NotificationSettings:
    row = db.get(SystemSetting, SETTINGS_KEY)
    return NotificationSettings.model_validate(row.value) if row else NotificationSettings()


def save_settings(db: DbSession, actor: Principal, s: NotificationSettings) -> NotificationSettings:
    row = db.get(SystemSetting, SETTINGS_KEY)
    value = s.model_dump()
    if row is None:
        db.add(SystemSetting(key=SETTINGS_KEY, value=value, updated_by=actor.user_id))
    else:
        row.value, row.updated_by = value, actor.user_id
    audit.record(db, "notifications.settings_changed", actor_id=actor.user_id, entity_type="settings", after=value,
                 ip=actor.ip)
    db.commit()
    return s


# --- recipients -------------------------------------------------------------------------------
def users_with(db: DbSession, code: str) -> list[uuid.UUID]:
    """Active people whose roles grant ``code``."""
    holders = (select(user_roles.c.user_id)
               .join(role_permissions, role_permissions.c.role_id == user_roles.c.role_id)
               .join(Permission, Permission.id == role_permissions.c.permission_id)
               .where(Permission.code == code))
    return list(db.scalars(select(User.id).where(User.is_active.is_(True), User.id.in_(holders))))


def when(dt: datetime) -> str:
    """A time as people in the office read it."""
    return dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


def app_link(requirement_id: uuid.UUID, application_id: uuid.UUID) -> str:
    """Opens the candidate's application on the requirement's pipeline."""
    return f"/requirements/{requirement_id}?application={application_id}"


# --- producing --------------------------------------------------------------------------------
def notify(db: DbSession, type_: str, user_ids: Iterable[uuid.UUID | None], *, title: str, key: str,
           link: str | None = None, body: str | None = None, exclude: uuid.UUID | None = None,
           settings: NotificationSettings | None = None) -> int:
    """Create one notice per person (skipping ``exclude``, usually the person who acted). No commit.
    Returns how many were new."""
    if type_ not in BY_CODE:
        raise ValueError(f"unknown notification type {type_!r}")
    s = settings or load_settings(db)
    rule = s.types[type_]
    wanted = {u for u in user_ids if u is not None and u != exclude}
    if not rule.enabled or not wanted:
        return 0
    active = set(db.scalars(select(User.id).where(User.id.in_(wanted), User.is_active.is_(True))))
    prefs = {p.user_id: p for p in db.scalars(select(NotificationPreference).where(
        NotificationPreference.user_id.in_(active), NotificationPreference.type == type_))}
    rows: list[dict[str, Any]] = []
    for uid in active:
        p = prefs.get(uid)
        in_app = p.in_app if p else True
        email = rule.email and (p.email if p else True)
        if not in_app and not email:
            continue
        rows.append({"id": uuid7(), "user_id": uid, "type": type_, "title": title[:300], "body": body,
                     "link": link, "dedupe_key": key[:200], "in_app": in_app,
                     "email_state": "pending" if email else "none"})
    if not rows:
        return 0
    result = db.execute(insert(Notification).values(rows)
                        .on_conflict_do_nothing(constraint="uq_notifications_user_key")
                        .returning(Notification.id))
    return len(result.all())


# --- reading ----------------------------------------------------------------------------------
def unread_count(db: DbSession, user_id: uuid.UUID) -> int:
    return db.scalar(select(func.count()).select_from(Notification).where(
        Notification.user_id == user_id, Notification.in_app.is_(True), Notification.read_at.is_(None))) or 0


def mine(db: DbSession, user_id: uuid.UUID, *, unread_only: bool, limit: int) -> list[Notification]:
    stmt = select(Notification).where(Notification.user_id == user_id, Notification.in_app.is_(True))
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    return list(db.scalars(stmt.order_by(Notification.created_at.desc()).limit(limit)))


def mark_read(db: DbSession, user_id: uuid.UUID, notification_id: uuid.UUID) -> Notification:
    n = db.get(Notification, notification_id)
    if n is None or n.user_id != user_id:
        raise NotFound("Notification not found.")
    if n.read_at is None:
        n.read_at = utcnow()
        db.commit()
    return n


def mark_all_read(db: DbSession, user_id: uuid.UUID) -> int:
    result = db.execute(update(Notification).where(Notification.user_id == user_id, Notification.read_at.is_(None))
                        .values(read_at=utcnow()))
    db.commit()
    return int(getattr(result, "rowcount", 0) or 0)


# --- preferences ------------------------------------------------------------------------------
@dataclass(frozen=True)
class Choice:
    code: str
    label: str
    description: str
    enabled: bool  # switched on by the administrator
    email_allowed: bool  # email approved by the administrator
    in_app: bool
    email: bool


def preferences(db: DbSession, user_id: uuid.UUID) -> list[Choice]:
    s = load_settings(db)
    mine_ = {p.type: p for p in db.scalars(select(NotificationPreference)
                                           .where(NotificationPreference.user_id == user_id))}
    out = []
    for t in TYPES:
        rule, p = s.types[t.code], mine_.get(t.code)
        out.append(Choice(t.code, t.label, t.description, rule.enabled, rule.email,
                          p.in_app if p else True, p.email if p else True))
    return out


def save_preferences(db: DbSession, user_id: uuid.UUID, choices: dict[str, tuple[bool, bool]]) -> list[Choice]:
    unknown = set(choices) - set(CODES)
    if unknown:
        raise NotFound(f"Unknown notification type: {sorted(unknown)[0]}.")
    for code, (in_app, email) in choices.items():
        db.execute(insert(NotificationPreference).values(user_id=user_id, type=code, in_app=in_app, email=email)
                   .on_conflict_do_update(index_elements=["user_id", "type"],
                                          set_={"in_app": in_app, "email": email}))
    db.commit()
    return preferences(db, user_id)


# --- email (worker) ---------------------------------------------------------------------------
def _mail(n: Notification, to: str) -> Mail:
    base = get_settings().base_url.rstrip("/")
    lines = [n.title]
    if n.body:
        lines += ["", n.body]
    if n.link:
        lines += ["", f"Open: {base}{n.link}"]
    lines += ["", "You receive this because of your notification settings in LeadIC Recruit "
                  f"({base}/notifications)."]
    return Mail(to=to, subject=f"LeadIC Recruit: {n.title}"[:200], text="\n".join(lines))


def send_emails(db: DbSession, mailer: Mailer, *, limit: int = 50) -> int:
    """Email pending notices. Rows are locked and skipped by other workers. A notice is emailed once
    (a worker stopped mid-run may repeat it) and given up after three failures."""
    due = list(db.scalars(select(Notification).where(Notification.email_state == "pending")
                          .order_by(Notification.created_at).limit(limit).with_for_update(skip_locked=True)))
    sent = 0
    for n in due:
        user = db.get(User, n.user_id)
        if user is None or not user.is_active:
            n.email_state = "failed"
            continue
        try:
            mailer.send(_mail(n, user.email))
        except Exception:  # any SMTP or network problem: retried on the next run
            log.warning("notification email could not be sent", extra={"notification_id": str(n.id)})
            n.email_attempts += 1
            if n.email_attempts >= MAX_EMAIL_ATTEMPTS:
                n.email_state = "failed"
            continue
        n.email_state, n.emailed_at, n.email_attempts = "sent", utcnow(), n.email_attempts + 1
        sent += 1
    db.commit()
    return sent


def purge_old(db: DbSession) -> int:
    """Read notices older than 90 days are removed (housekeeping)."""
    cutoff = utcnow() - KEEP_READ_FOR
    result = db.execute(delete(Notification).where(Notification.read_at.is_not(None),
                                                              Notification.created_at < cutoff))
    db.commit()
    return int(getattr(result, "rowcount", 0) or 0)
