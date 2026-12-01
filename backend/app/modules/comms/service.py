"""Candidate communication (ADR-011, ADR-014).

Every outbound email passes the same server-side gate twice (when it is queued and again just
before it is sent): the candidate is active and not "do not contact", consent for the channel was
not withdrawn, the sender may see the candidate's contact details, no placeholder is left, and the
daily limit is not reached. Quiet hours delay sending; they never drop a message.

WhatsApp, LinkedIn and phone have no approved API (docs/03): LeadIC prepares the text, the
recruiter sends it from their own app, and the message is *logged* here.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from email.utils import make_msgid
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import utcnow
from app.core.config import Environment, get_settings
from app.core.crypto import DecryptionError, SecretBox
from app.core.errors import AppError, Conflict, NotFound, PermissionDenied, Unprocessable
from app.modules.ai import service as ai
from app.modules.ai.outputs import MessageDraft
from app.modules.ai.providers import AIProvider
from app.modules.ai.redact import Redacted, redact
from app.modules.comms import ics, render
from app.modules.comms.inbound import is_opt_out, parse
from app.modules.comms.models import PURPOSES, Communication, CommunicationTemplate, Mailbox
from app.modules.comms.transport import Account, Outgoing, Transport, TransportError, build_email
from app.modules.identity.models import SystemSetting, User
from app.modules.identity.principal import Principal
from app.modules.notifications import service as notices
from app.modules.requirements import service as requirements
from app.modules.requirements.models import JobRequirement
from app.modules.talent import normalise
from app.modules.talent.models import Candidate, CandidateConsent
from app.modules.talent.privacy import access_for

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
SETTINGS_KEY = "messaging"
ORG_IMAP_KEY = "messaging_org_imap"
MAX_ATTEMPTS = 3
STUCK_AFTER = timedelta(minutes=30)
MANUAL = ("whatsapp", "linkedin", "phone")
SENDABLE = ("draft", "rejected")


# --- settings --------------------------------------------------------------------------------
class MessagingSettings(BaseModel):
    quiet_start: str = Field("21:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    quiet_end: str = Field("08:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    daily_email_limit: int = Field(150, ge=1, le=2_000)
    approval_purposes: list[str] = Field(default_factory=list)

    @field_validator("approval_purposes")
    @classmethod
    def _known(cls, v: list[str]) -> list[str]:
        unknown = set(v) - set(PURPOSES)
        if unknown:
            raise ValueError(f"unknown purposes: {sorted(unknown)}")
        return sorted(set(v))


def load_settings(db: DbSession) -> MessagingSettings:
    row = db.get(SystemSetting, SETTINGS_KEY)
    return MessagingSettings.model_validate(row.value) if row else MessagingSettings()


def save_settings(db: DbSession, actor: Principal, s: MessagingSettings) -> MessagingSettings:
    row = db.get(SystemSetting, SETTINGS_KEY)
    if row is None:
        db.add(SystemSetting(key=SETTINGS_KEY, value=s.model_dump(), updated_by=actor.user_id))
    else:
        row.value, row.updated_by = s.model_dump(), actor.user_id
    audit.record(db, "messaging.settings_changed", actor_id=actor.user_id, entity_type="settings",
                 after=s.model_dump(), ip=actor.ip)
    db.commit()
    return s


def _hhmm(v: str) -> time:
    h, m = v.split(":")
    return time(int(h), int(m))


def next_allowed(now: datetime, s: MessagingSettings) -> datetime:
    """``now`` if outside quiet hours (India time), else the end of the quiet period."""
    local = now.astimezone(IST)
    start, end = _hhmm(s.quiet_start), _hhmm(s.quiet_end)
    t = local.time()
    quiet = (t >= start or t < end) if start > end else (start <= t < end)
    if not quiet:
        return now
    day = local.date() if t < end else local.date() + timedelta(days=1)
    return datetime.combine(day, end, tzinfo=IST)


# --- mailboxes -------------------------------------------------------------------------------
def _box() -> SecretBox:
    return SecretBox(get_settings().encryption_keyring)


def _context(user_id: uuid.UUID) -> str:
    return f"mailbox:{user_id}"


def my_mailbox(db: DbSession, user_id: uuid.UUID) -> Mailbox | None:
    return db.scalar(select(Mailbox).where(Mailbox.user_id == user_id))


def save_mailbox(db: DbSession, actor: Principal, data: dict[str, Any], password: str | None) -> Mailbox:
    mb = my_mailbox(db, actor.user_id)
    if mb is None and not password:
        raise Unprocessable("Enter the mailbox app password.")
    if mb is None:
        mb = Mailbox(user_id=actor.user_id, password_enc=b"", **data)
        db.add(mb)
        db.flush()
    else:
        for k, v in data.items():
            setattr(mb, k, v)
    if password:
        mb.password_enc = _box().encrypt(password, context=_context(actor.user_id))
    mb.status, mb.last_error, mb.verified_at = "unverified", None, None
    mb.imap_uidvalidity = mb.imap_last_uid = None
    audit.record(db, "mailbox.saved", actor_id=actor.user_id, entity_type="mailbox", entity_id=mb.id,
                 after={"email": mb.email, "smtp_host": mb.smtp_host, "imap": bool(mb.imap_host),
                        "password_changed": bool(password)}, ip=actor.ip)
    db.commit()
    return mb


def delete_mailbox(db: DbSession, actor: Principal) -> None:
    mb = my_mailbox(db, actor.user_id)
    if mb is None:
        raise NotFound("No mailbox is connected.")
    db.delete(mb)
    audit.record(db, "mailbox.removed", actor_id=actor.user_id, entity_type="mailbox", entity_id=mb.id, ip=actor.ip)
    db.commit()


def _account(mb: Mailbox) -> Account:
    try:
        password = _box().decrypt(mb.password_enc, context=_context(mb.user_id))
    except DecryptionError as exc:
        raise Conflict("The saved mailbox password cannot be read. Enter it again.") from exc
    return Account(email=mb.email, display_name=mb.display_name, smtp_host=mb.smtp_host, smtp_port=mb.smtp_port,
                   smtp_security=mb.smtp_security, username=mb.username, password=password,
                   imap_host=mb.imap_host, imap_port=mb.imap_port)


def verify_mailbox(db: DbSession, actor: Principal, transport: Transport) -> Mailbox:
    mb = my_mailbox(db, actor.user_id)
    if mb is None:
        raise NotFound("No mailbox is connected.")
    try:
        transport.verify(_account(mb))
    except TransportError as exc:
        mb.status, mb.last_error = "failed", str(exc)[:300]
    else:
        mb.status, mb.last_error, mb.verified_at = "ok", None, utcnow()
    db.commit()
    return mb


def org_account() -> Account | None:
    s = get_settings()
    if not (s.smtp_host and s.smtp_username and s.mail_from):
        return None
    return Account(email=s.mail_from, display_name="LeadIC Design", smtp_host=s.smtp_host, smtp_port=s.smtp_port,
                   smtp_security="ssl" if s.smtp_use_ssl else "starttls", username=s.smtp_username,
                   password=s.smtp_password, imap_host=s.imap_host or None, imap_port=s.imap_port)


@dataclass(frozen=True)
class Sender:
    account: Account
    mailbox_id: uuid.UUID | None
    from_name: str
    reply_to: str | None


def sender_for(db: DbSession, user_id: uuid.UUID) -> Sender:
    """The recruiter's own verified mailbox, else the organisation mailbox with their address as Reply-To."""
    user = db.get(User, user_id)
    name = user.full_name if user else "LeadIC Recruit"
    mb = my_mailbox(db, user_id)
    if mb is not None and mb.status == "ok":
        return Sender(_account(mb), mb.id, mb.display_name, None)
    org = org_account()
    if org is None:
        if get_settings().app_env is Environment.PRODUCTION:
            raise Conflict("No mailbox is set up. Connect your mailbox on your account page, or ask an "
                           "administrator to configure the company mailbox.")
        # Development/tests: mail is written to files or memory, never sent, so no credentials exist.
        s = get_settings()
        org = Account(email=s.mail_from or "recruit@localhost", display_name="LeadIC Design", smtp_host="localhost",
                      smtp_port=s.smtp_port, smtp_security="starttls", username=s.smtp_username,
                      password=s.smtp_password)
    return Sender(org, None, f"{name} (LeadIC Design)", user.email if user else None)


# --- templates -------------------------------------------------------------------------------
def _check_template(channel: str, subject: str | None, body: str) -> None:
    bad = render.unknown_placeholders(f"{subject or ''}\n{body}")
    if bad:
        raise Unprocessable(f"Unknown placeholders: {', '.join(bad)}.")
    if channel == "email" and not (subject or "").strip():
        raise Unprocessable("An email template needs a subject.")


def templates(db: DbSession, *, include_archived: bool = False) -> list[CommunicationTemplate]:
    stmt = select(CommunicationTemplate).order_by(CommunicationTemplate.channel, CommunicationTemplate.name)
    if not include_archived:
        stmt = stmt.where(CommunicationTemplate.status == "active")
    return list(db.scalars(stmt))


def save_template(db: DbSession, actor: Principal, template_id: uuid.UUID | None, data: dict[str, Any]) -> \
        CommunicationTemplate:
    _check_template(data["channel"], data.get("subject"), data["body"])
    if data["channel"] != "email":
        data["subject"] = None
    if template_id is None:
        t = CommunicationTemplate(created_by=actor.user_id, updated_by=actor.user_id, **data)
        db.add(t)
        db.flush()
        action = "template.created"
    else:
        found = db.get(CommunicationTemplate, template_id)
        if found is None:
            raise NotFound("Template not found.")
        t = found
        for k, v in data.items():
            setattr(t, k, v)
        t.version += 1
        t.updated_by = actor.user_id
        action = "template.updated"
    audit.record(db, action, actor_id=actor.user_id, entity_type="template", entity_id=t.id,
                 after={"ref": t.name, "channel": t.channel, "status": t.status, "version": t.version}, ip=actor.ip)
    db.commit()
    return t


# --- rendering -------------------------------------------------------------------------------
class InviteIn(BaseModel):
    start: datetime
    duration_minutes: int = Field(60, ge=15, le=480)
    location: str | None = Field(None, max_length=300)
    url: str | None = Field(None, max_length=500, pattern=r"^https://")

    @field_validator("start")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("start must include a time zone")
        return v


def _req(db: DbSession, principal: Principal, requirement_id: uuid.UUID | None) -> JobRequirement | None:
    return requirements.get_visible(db, principal, requirement_id) if requirement_id else None


def values_for(db: DbSession, actor: Principal, c: Candidate, req: JobRequirement | None,
               invite: dict[str, Any] | None) -> dict[str, str | None]:
    user = db.get(User, actor.user_id)
    mb = my_mailbox(db, actor.user_id)
    exp = None
    if req is not None and (req.exp_min is not None or req.exp_max is not None):
        lo, hi = req.exp_min, req.exp_max
        exp = f"{lo:g}-{hi:g} years" if lo is not None and hi is not None else (
            f"{lo:g}+ years" if lo is not None else f"up to {hi:g} years")
    v: dict[str, str | None] = {
        "candidate.first_name": render.first_name(c.full_name),
        "candidate.full_name": c.full_name,
        "requirement.title": req.title if req else None,
        "requirement.locations": ", ".join(req.locations or []) or None if req else None,
        "requirement.experience": exp,
        "client.name": req.client.name if req is not None and getattr(req, "client", None) else None,
        "recruiter.name": user.full_name if user else None,
        "recruiter.email": mb.email if mb is not None and mb.status == "ok" else (user.email if user else None),
    }
    if invite:
        start = datetime.fromisoformat(invite["start"]).astimezone(IST)
        v["interview.date"] = start.strftime("%a %d %b %Y")
        v["interview.time"] = start.strftime("%I:%M %p").lstrip("0") + " IST"
        v["interview.link"] = invite.get("url") or invite.get("location")
    return v


def _address(c: Candidate, channel: str) -> str | None:
    if channel == "email":
        return c.primary_email
    if channel in ("whatsapp", "phone"):
        return c.primary_phone
    return c.linkedin_url


# --- checks ----------------------------------------------------------------------------------
@dataclass(frozen=True)
class Problem:
    code: str
    message: str
    blocking: bool = True


def consent_withdrawn(db: DbSession, candidate_id: uuid.UUID, channel: str) -> bool:
    channels = ("any",) if channel == "linkedin" else (channel, "any")
    latest: dict[str, str] = {}
    for ch, state in db.execute(select(CandidateConsent.channel, CandidateConsent.state)
                                .where(CandidateConsent.candidate_id == candidate_id,
                                       CandidateConsent.purpose == "recruitment",
                                       CandidateConsent.channel.in_(channels))
                                .order_by(CandidateConsent.recorded_at.desc())):
        latest.setdefault(ch, state)
    return "withdrawn" in latest.values()


def _sent_today(db: DbSession, user_id: uuid.UUID) -> int:
    midnight = datetime.combine(utcnow().astimezone(IST).date(), time(0), tzinfo=IST)
    return db.scalar(select(func.count()).select_from(Communication).where(
        Communication.created_by == user_id, Communication.channel == "email",
        Communication.direction == "outbound", Communication.status.in_(("queued", "sending", "sent")),
        Communication.approved_at >= midnight)) or 0


def problems(db: DbSession, principal: Principal, c: Candidate, *, channel: str, subject: str | None, body: str,
             sender_id: uuid.UUID | None = None) -> list[Problem]:
    out: list[Problem] = []
    if c.status != "active":
        out.append(Problem("inactive", "This profile is merged or removed."))
    if c.do_not_contact:
        out.append(Problem("do_not_contact", "The candidate is marked do not contact."))
    if consent_withdrawn(db, c.id, channel):
        out.append(Problem("consent_withdrawn", f"The candidate withdrew consent to be contacted by {channel}."))
    if not access_for(db, principal, [c])[c.id].contact:
        out.append(Problem("no_contact_access", "Contact details are hidden from you. Reveal them first (recorded) "
                                                "or ask the candidate's owner to send this."))
    address = _address(c, channel)
    if not address:
        out.append(Problem("no_address", {"email": "The candidate has no email address.",
                                          "linkedin": "The candidate has no LinkedIn profile link."}.get(
            channel, "The candidate has no mobile number.")))
    elif channel == "whatsapp" and not normalise.phone(address):
        out.append(Problem("bad_phone", "The mobile number is not in a usable format."))
    left = render.leftover(f"{subject or ''}\n{body}")
    if left:
        out.append(Problem("placeholders", f"Fill in or remove: {', '.join(dict.fromkeys(left))}."))
    if not body.strip():
        out.append(Problem("empty", "The message is empty."))
    if channel == "email":
        if not (subject or "").strip():
            out.append(Problem("no_subject", "Add a subject."))
        s = load_settings(db)
        if _sent_today(db, sender_id or principal.user_id) >= s.daily_email_limit:
            out.append(Problem("daily_limit", f"The daily limit of {s.daily_email_limit} emails is reached. "
                                              "It resets at midnight."))
        if next_allowed(utcnow(), s) != utcnow():
            out.append(Problem("quiet_hours", f"Quiet hours ({s.quiet_start}-{s.quiet_end} IST): the email will be "
                                              "sent when they end.", blocking=False))
    return out


def _raise_blocking(found: list[Problem]) -> None:
    blocking = [p for p in found if p.blocking]
    if blocking:
        raise Unprocessable(" ".join(p.message for p in blocking),
                            extra={"problems": [p.code for p in blocking]})


# --- compose ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class Preview:
    subject: str | None
    body: str
    missing: list[str]
    problems: list[Problem]
    whatsapp_url: str | None


def preview(db: DbSession, actor: Principal, *, candidate_id: uuid.UUID, channel: str,
            requirement_id: uuid.UUID | None, subject: str | None, body: str,
            invite: InviteIn | None) -> Preview:
    c = _candidate(db, candidate_id)
    req = _req(db, actor, requirement_id)
    inv = invite.model_dump(mode="json") if invite else None
    r = render.render(subject if channel == "email" else None, body, values_for(db, actor, c, req, inv))
    found = problems(db, actor, c, channel=channel, subject=r.subject, body=r.body)
    url = None
    if channel == "whatsapp" and not any(p.code in ("no_contact_access", "no_address", "bad_phone") for p in found):
        digits = (normalise.phone(c.primary_phone) or "").lstrip("+")
        url = f"https://wa.me/{digits}?text={quote(r.body)}"  # WhatsApp's documented click-to-chat link
    return Preview(r.subject, r.body, r.missing, found, url)


def _candidate(db: DbSession, candidate_id: uuid.UUID) -> Candidate:
    c = db.get(Candidate, candidate_id)
    if c is None or c.status == "anonymised":
        raise NotFound("Candidate not found.")
    return c


def create_draft(db: DbSession, actor: Principal, *, candidate_id: uuid.UUID, channel: str, purpose: str,
                 requirement_id: uuid.UUID | None, template_id: uuid.UUID | None, subject: str | None, body: str,
                 invite: InviteIn | None, ai_drafted: bool, invite_meta: dict[str, Any] | None = None,
                 bulk_batch_id: uuid.UUID | None = None) -> Communication:
    """``invite_meta`` (uid, sequence, cancelled) lets an interview keep one calendar entry across
    reschedules. ``bulk_batch_id`` marks a bulk message: it always needs a manager's approval."""
    if channel != "email":
        raise Unprocessable("Only email is sent from LeadIC. Log WhatsApp, LinkedIn and phone messages instead.")
    if invite is not None and purpose != "interview_invite":
        purpose = "interview_invite"
    c = _candidate(db, candidate_id)
    req = _req(db, actor, requirement_id)
    inv = invite.model_dump(mode="json") if invite else None
    r = render.render(subject, body, values_for(db, actor, c, req, inv))
    comm = Communication(candidate_id=c.id, requirement_id=req.id if req else None, template_id=template_id,
                         channel=channel, purpose=purpose, status="draft", subject=(r.subject or "")[:300],
                         body=r.body, ai_drafted=ai_drafted, invite=inv, created_by=actor.user_id,
                         bulk_batch_id=bulk_batch_id)
    if inv is not None:
        comm.invite = {**inv, "uid": f"{uuid.uuid4()}@leadic-recruit", "sequence": 0, **(invite_meta or {})}
    db.add(comm)
    db.flush()
    audit.record(db, "message.drafted", actor_id=actor.user_id, entity_type="candidate", entity_id=c.id,
                 after={"message_id": str(comm.id), "channel": channel, "purpose": purpose,
                        "ai_drafted": ai_drafted}, ip=actor.ip)
    db.commit()
    return comm


def _own(db: DbSession, actor: Principal, comm_id: uuid.UUID, *, for_update: bool = True) -> Communication:
    stmt = select(Communication).where(Communication.id == comm_id)
    if for_update:
        stmt = stmt.with_for_update()
    comm = db.scalar(stmt)
    if comm is None or comm.created_by != actor.user_id:
        raise NotFound("Message not found.")
    return comm


def update_draft(db: DbSession, actor: Principal, comm_id: uuid.UUID, *, subject: str | None, body: str) -> \
        Communication:
    comm = _own(db, actor, comm_id)
    if comm.status not in SENDABLE:
        raise Conflict("Only a draft or a returned message can be changed.")
    comm.subject, comm.body, comm.status, comm.review_note = (subject or "")[:300], body, "draft", None
    db.commit()
    return comm


def send(db: DbSession, actor: Principal, comm_id: uuid.UUID) -> Communication:
    """Send (or submit for approval) a draft. Nothing is sent from here: the row is queued for the sender."""
    if not actor.can("message.draft"):
        raise PermissionDenied()
    comm = _own(db, actor, comm_id)
    if comm.status not in SENDABLE:
        raise Conflict("This message has already been sent or submitted.")
    c = _candidate(db, comm.candidate_id)
    _raise_blocking(problems(db, actor, c, channel=comm.channel, subject=comm.subject, body=comm.body))
    settings = load_settings(db)
    if comm.purpose in settings.approval_purposes or not actor.can("message.send") or comm.bulk_batch_id:
        comm.status, comm.submitted_at = "pending_approval", utcnow()
        key = f"message.approval:batch:{comm.bulk_batch_id}" if comm.bulk_batch_id else f"message.approval:{comm.id}"
        notices.notify(db, "approval", notices.users_with(db, "message.approve"),
                       title=(f"Bulk email from {actor.full_name} needs your approval" if comm.bulk_batch_id else
                              f"Email to {c.full_name} needs your approval"),
                       body=f"Written by {actor.full_name}: “{comm.subject or ''}”", link="/messages", key=key,
                       exclude=actor.user_id)
        audit.record(db, "message.submitted", actor_id=actor.user_id, entity_type="candidate", entity_id=c.id,
                     after={"message_id": str(comm.id)}, ip=actor.ip)
        db.commit()
        return comm
    _queue(db, comm, c, approver=actor, settings=settings)
    audit.record(db, "message.queued", actor_id=actor.user_id, entity_type="candidate", entity_id=c.id,
                 after={"message_id": str(comm.id), "scheduled_for": comm.scheduled_for.isoformat()
                        if comm.scheduled_for else None}, ip=actor.ip)
    db.commit()
    return comm


def _queue(db: DbSession, comm: Communication, c: Candidate, *, approver: Principal,
           settings: MessagingSettings) -> None:
    if comm.created_by is None:
        raise Conflict("The author of this message no longer exists.")
    sender = sender_for(db, comm.created_by)
    domain = sender.account.email.rpartition("@")[2] or "localhost"
    now = utcnow()
    comm.status, comm.approved_by, comm.approved_at = "queued", approver.user_id, now
    comm.to_address, comm.from_address, comm.mailbox_id = c.primary_email, sender.account.email, sender.mailbox_id
    comm.message_id = comm.message_id or make_msgid(domain=domain)
    comm.thread_key = comm.thread_key or comm.message_id
    comm.scheduled_for = next_allowed(now, settings)
    comm.error = None


def approvals(db: DbSession) -> list[Communication]:
    return list(db.scalars(select(Communication).where(Communication.status == "pending_approval")
                           .order_by(Communication.submitted_at)))


def approve(db: DbSession, approver: Principal, comm_id: uuid.UUID) -> Communication:
    comm = db.scalar(select(Communication).where(Communication.id == comm_id).with_for_update())
    if comm is None or comm.status != "pending_approval":
        raise NotFound("No message is waiting for approval with this reference.")
    if comm.created_by == approver.user_id:
        raise PermissionDenied("Another person must approve your message.")
    c = _candidate(db, comm.candidate_id)
    # Checked again: the candidate may have opted out since it was submitted. Contact access was
    # checked for the author at submission; the daily limit is the author's.
    _raise_blocking([p for p in problems(db, approver, c, channel=comm.channel, subject=comm.subject, body=comm.body,
                                         sender_id=comm.created_by) if p.code != "no_contact_access"])
    _queue(db, comm, c, approver=approver, settings=load_settings(db))
    _tell_author(db, comm, c, approved=True, by=approver)
    audit.record(db, "message.approved", actor_id=approver.user_id, entity_type="candidate", entity_id=c.id,
                 after={"message_id": str(comm.id)}, ip=approver.ip)
    db.commit()
    return comm


def _tell_author(db: DbSession, comm: Communication, c: Candidate, *, approved: bool, by: Principal,
                 note: str | None = None) -> None:
    verdict = "approved" if approved else "returned"
    if comm.bulk_batch_id:
        title, key = f"Your bulk email was {verdict}", f"message.{verdict}:batch:{comm.bulk_batch_id}"
    else:
        title, key = f"Your email to {c.full_name} was {verdict}", f"message.{verdict}:{comm.id}"
    notices.notify(db, "approval", [comm.created_by], title=title, link="/messages", key=key, exclude=by.user_id,
                   body=f"By {by.full_name}." + (f" “{note}”" if note else ""))


def reject(db: DbSession, approver: Principal, comm_id: uuid.UUID, note: str) -> Communication:
    comm = db.scalar(select(Communication).where(Communication.id == comm_id).with_for_update())
    if comm is None or comm.status != "pending_approval":
        raise NotFound("No message is waiting for approval with this reference.")
    comm.status, comm.review_note = "rejected", note
    _tell_author(db, comm, _candidate(db, comm.candidate_id), approved=False, by=approver, note=note)
    audit.record(db, "message.returned", actor_id=approver.user_id, entity_type="candidate",
                 entity_id=comm.candidate_id, after={"message_id": str(comm.id)}, ip=approver.ip)
    db.commit()
    return comm


def approve_batch(db: DbSession, approver: Principal, batch_id: uuid.UUID) -> tuple[list[uuid.UUID], dict[str, str]]:
    """Approve every waiting message of a bulk send. Each is checked on its own; failures are reported."""
    ids = list(db.scalars(select(Communication.id).where(Communication.bulk_batch_id == batch_id,
                                                         Communication.status == "pending_approval")))
    if not ids:
        raise NotFound("No bulk messages are waiting for approval with this reference.")
    approved, skipped = [], {}
    for cid in ids:
        try:
            approve(db, approver, cid)
            approved.append(cid)
        except AppError as exc:
            db.rollback()
            skipped[str(cid)] = str(exc)
    return approved, skipped


def cancel(db: DbSession, actor: Principal, comm_id: uuid.UUID) -> Communication:
    comm = _own(db, actor, comm_id)
    if comm.status not in ("draft", "pending_approval", "rejected", "queued"):
        raise Conflict("This message can no longer be cancelled.")
    comm.status = "cancelled"
    audit.record(db, "message.cancelled", actor_id=actor.user_id, entity_type="candidate",
                 entity_id=comm.candidate_id, after={"message_id": str(comm.id)}, ip=actor.ip)
    db.commit()
    return comm


def log_manual(db: DbSession, actor: Principal, *, candidate_id: uuid.UUID, channel: str, direction: str,
               purpose: str, requirement_id: uuid.UUID | None, body: str) -> Communication:
    """Record a WhatsApp, LinkedIn or phone message the recruiter sent (or received) outside LeadIC."""
    if channel not in MANUAL:
        raise Unprocessable("Email is sent from LeadIC, not logged.")
    c = _candidate(db, candidate_id)
    req = _req(db, actor, requirement_id)
    if direction == "outbound":
        blocking = [p for p in problems(db, actor, c, channel=channel, subject=None, body=body)
                    if p.blocking and p.code in ("do_not_contact", "consent_withdrawn", "inactive")]
        _raise_blocking(blocking)
    comm = Communication(candidate_id=c.id, requirement_id=req.id if req else None, channel=channel,
                         direction=direction, purpose=purpose, status="logged", body=body, created_by=actor.user_id,
                         sent_at=utcnow(), approved_by=actor.user_id, approved_at=utcnow())
    db.add(comm)
    db.flush()
    audit.record(db, "message.logged", actor_id=actor.user_id, entity_type="candidate", entity_id=c.id,
                 after={"message_id": str(comm.id), "channel": channel, "direction": direction}, ip=actor.ip)
    db.commit()
    return comm


def for_candidate(db: DbSession, candidate_id: uuid.UUID) -> list[Communication]:
    return list(db.scalars(select(Communication).where(Communication.candidate_id == candidate_id,
                                                       Communication.status != "cancelled")
                           .order_by(Communication.created_at.desc()).limit(200)))


def mine(db: DbSession, actor: Principal, status: str | None) -> list[Communication]:
    stmt = select(Communication).where(Communication.created_by == actor.user_id)
    if status:
        stmt = stmt.where(Communication.status == status)
    return list(db.scalars(stmt.order_by(Communication.created_at.desc()).limit(200)))


# --- AI drafting -----------------------------------------------------------------------------
def ai_draft(db: DbSession, provider: AIProvider, actor: Principal, *, candidate_id: uuid.UUID,
             requirement_id: uuid.UUID | None, channel: str, purpose: str, instructions: str) -> MessageDraft:
    """The AI sees the purpose, the recruiter's (redacted) instructions and job facts only: no candidate
    data. It writes placeholders, which are filled in locally afterwards."""
    c = _candidate(db, candidate_id)
    req = _req(db, actor, requirement_id)
    facts: dict[str, Any] = {"channel": channel, "purpose": purpose,
                             "instructions": redact(instructions, person_names=[c.full_name], drop_lines=False).text}
    if req is not None:
        facts["requirement"] = {
            "title": req.title, "locations": req.locations, "work_mode": req.work_mode,
            "experience_years": [float(req.exp_min) if req.exp_min is not None else None,
                                 float(req.exp_max) if req.exp_max is not None else None],
            "mandatory_skills": [s.skill.name for s in req.skills if s.importance == "mandatory"],
        }
    doc = Redacted(json.dumps(facts, ensure_ascii=False), {})
    outcome = ai.run_task(db, provider, task="message.draft", document=doc, output_model=MessageDraft,
                          entity_type="candidate", entity_id=c.id, related_id=req.id if req else None,
                          actor_id=actor.user_id,
                          prompt_vars={"placeholders": ", ".join("{{" + k + "}}" for k in render.PLACEHOLDERS)})
    draft = outcome.output
    if not isinstance(draft, MessageDraft):  # pragma: no cover - run_task validates against the model
        raise AppError("The AI returned an unexpected result.")
    return draft


# --- sending (worker) ------------------------------------------------------------------------
def _outgoing(db: DbSession, comm: Communication, c: Candidate, sender: Sender) -> Outgoing:
    ics_text = None
    if comm.invite:
        inv = comm.invite
        start = datetime.fromisoformat(inv["start"])
        author = db.get(User, comm.created_by) if comm.created_by else None
        ics_text = ics.build(ics.Invite(
            uid=inv["uid"], sequence=int(inv.get("sequence", 0)), start=start,
            end=start + timedelta(minutes=int(inv.get("duration_minutes", 60))),
            summary=comm.subject or "Interview", description=comm.body, location=inv.get("location"),
            url=inv.get("url"), organizer_email=sender.reply_to or sender.account.email,
            organizer_name=author.full_name if author else sender.from_name,
            attendee_email=comm.to_address or "", attendee_name=c.full_name,
            cancelled=bool(inv.get("cancelled"))))
    return Outgoing(from_email=sender.account.email, from_name=sender.from_name, to=comm.to_address or "",
                    subject=comm.subject or "", text=comm.body, message_id=comm.message_id or make_msgid(),
                    reply_to=sender.reply_to, in_reply_to=comm.in_reply_to, ics=ics_text,
                    ics_method="CANCEL" if comm.invite and comm.invite.get("cancelled") else "REQUEST")


def deliver_due(db: DbSession, transport: Transport, *, limit: int = 20, only: uuid.UUID | None = None) -> int:
    """Send queued emails that are due. Safe to run concurrently (rows are locked and skipped).
    ``only`` sends one message straight away (used right after a user sends, for instant feedback)."""
    now = utcnow()
    # A row left in "sending" means a worker stopped mid-send: it may or may not have gone out, so it
    # is marked failed for a person to check rather than sent twice.
    for stuck in db.scalars(select(Communication).where(Communication.status == "sending",
                                                        Communication.scheduled_for < now - STUCK_AFTER)):
        stuck.status, stuck.error = "failed", "Sending was interrupted; check the sent folder before retrying."
    db.commit()
    stmt = select(Communication).where(Communication.status == "queued", Communication.scheduled_for <= now)
    if only is not None:
        stmt = stmt.where(Communication.id == only)
    due = list(db.scalars(stmt.order_by(Communication.scheduled_for).limit(limit).with_for_update(skip_locked=True)))
    for comm in due:
        comm.status = "sending"
    db.commit()
    sent = 0
    for comm in due:
        c = db.get(Candidate, comm.candidate_id)
        if c is None or c.status != "active" or c.do_not_contact or consent_withdrawn(db, c.id, "email"):
            comm.status, comm.error = "cancelled", "Not sent: the candidate can no longer be contacted."
            db.commit()
            continue
        try:
            if comm.created_by is None:
                raise Conflict("The author of this message no longer exists.")
            sender = sender_for(db, comm.created_by)
            transport.send(sender.account, build_email(_outgoing(db, comm, c, sender)))
        except (TransportError, AppError) as exc:
            comm.attempts += 1
            comm.error = str(exc)[:300]
            if comm.attempts < MAX_ATTEMPTS:
                comm.status, comm.scheduled_for = "queued", utcnow() + timedelta(minutes=5 * comm.attempts)
            else:
                comm.status = "failed"
                _tell_failure(db, comm, c)
            db.commit()
            continue
        comm.status, comm.sent_at, comm.attempts, comm.error = "sent", utcnow(), comm.attempts + 1, None
        db.commit()
        sent += 1
    return sent


def _tell_failure(db: DbSession, comm: Communication, c: Candidate) -> None:
    """Integration failure: the author, and once a day the people who look after integrations."""
    notices.notify(db, "integration.failure", [comm.created_by], title=f"Email to {c.full_name} could not be sent",
                   body=comm.error, link="/messages", key=f"email.failed:{comm.id}")
    notices.notify(db, "integration.failure", notices.users_with(db, "integration.manage"),
                   title="Candidate emails are failing", body=f"Latest error: {comm.error}",
                   link="/messages", key=f"email.failed:{utcnow().date().isoformat()}")


def retry(db: DbSession, actor: Principal, comm_id: uuid.UUID) -> Communication:
    comm = _own(db, actor, comm_id)
    if comm.status != "failed":
        raise Conflict("Only a failed message can be retried.")
    c = _candidate(db, comm.candidate_id)
    _raise_blocking([p for p in problems(db, actor, c, channel=comm.channel, subject=comm.subject, body=comm.body)
                     if p.code != "daily_limit"])
    comm.status, comm.attempts, comm.scheduled_for = "queued", 0, next_allowed(utcnow(), load_settings(db))
    db.commit()
    return comm


# --- replies (worker) ------------------------------------------------------------------------
def ingest(db: DbSession, raw: bytes, mailbox_email: str) -> Communication | None:
    """Store a reply to one of our messages. Any other mail in the mailbox is ignored and not stored."""
    try:
        r = parse(raw)
    except (ValueError, LookupError):
        return None
    if r.automatic or not r.in_reply_to:
        return None
    original = db.scalar(select(Communication).where(Communication.message_id.in_(r.in_reply_to),
                                                     Communication.direction == "outbound")
                         .order_by(Communication.created_at.desc()).limit(1))
    if original is None:
        return None
    if r.message_id and db.scalar(select(Communication.id).where(Communication.message_id == r.message_id)):
        return None  # already stored
    opt_out = is_opt_out(r.text)
    reply = Communication(candidate_id=original.candidate_id, requirement_id=original.requirement_id,
                          channel="email", direction="inbound", purpose=original.purpose, status="received",
                          subject=r.subject, body=r.text or "(no text)", from_address=r.from_email,
                          to_address=mailbox_email, message_id=r.message_id, in_reply_to=original.message_id,
                          thread_key=original.thread_key, opt_out=opt_out, sent_at=utcnow())
    db.add(reply)
    db.flush()
    cand = db.get(Candidate, original.candidate_id)
    who = cand.full_name if cand else (r.from_email or "A candidate")
    notices.notify(db, "candidate.awaiting_action", [original.created_by],
                   title=f"{who} replied" + (" and asked not to be contacted again" if opt_out else ""),
                   body=f"“{reply.subject or ''}”", link=f"/candidates/{original.candidate_id}",
                   key=f"reply:{reply.id}")
    if opt_out:
        db.add(CandidateConsent(candidate_id=original.candidate_id, purpose="recruitment", channel="email",
                                state="withdrawn", evidence=f"Email reply asked to stop ({r.message_id or 'no id'})"))
        audit.record(db, "candidate.consent_recorded", actor_id=None, entity_type="candidate",
                     entity_id=original.candidate_id,
                     after={"purpose": "recruitment", "channel": "email", "state": "withdrawn", "via": "reply"})
    db.commit()
    return reply


def poll_replies(db: DbSession, transport: Transport) -> int:
    stored = 0
    for mb in db.scalars(select(Mailbox).where(Mailbox.status == "ok", Mailbox.imap_host.is_not(None))):
        try:
            got = transport.fetch(_account(mb), mb.imap_uidvalidity, mb.imap_last_uid)
        except (TransportError, AppError) as exc:
            mb.last_error = str(exc)[:300]
            notices.notify(db, "integration.failure", [mb.user_id], title="Your mailbox could not be read",
                           body=f"Replies are not being collected: {mb.last_error}", link="/messages",
                           key=f"imap:{mb.id}:{utcnow().date().isoformat()}")
            db.commit()
            continue
        mb.imap_uidvalidity, mb.imap_last_uid, mb.last_polled_at, mb.last_error = (
            got.uidvalidity, got.last_uid, utcnow(), None)
        db.commit()
        stored += sum(1 for raw in got.messages if ingest(db, raw, mb.email) is not None)
    org = org_account()
    if org is not None and org.imap_host:
        row = db.get(SystemSetting, ORG_IMAP_KEY)
        state = dict(row.value) if row else {}
        try:
            got = transport.fetch(org, state.get("uidvalidity"), state.get("last_uid"))
        except TransportError as exc:
            log.warning("company mailbox could not be read: %s", exc)
            notices.notify(db, "integration.failure", notices.users_with(db, "integration.manage"),
                           title="The company mailbox could not be read", body=str(exc)[:300], link="/messages",
                           key=f"imap:org:{utcnow().date().isoformat()}")
            db.commit()
            return stored
        value = {"uidvalidity": got.uidvalidity, "last_uid": got.last_uid}
        if row is None:
            db.add(SystemSetting(key=ORG_IMAP_KEY, value=value))
        else:
            row.value = value
        db.commit()
        stored += sum(1 for raw in got.messages if ingest(db, raw, org.email) is not None)
    return stored


def unread_replies(db: DbSession, user_id: uuid.UUID) -> int:
    """Replies to this user's messages in the last 14 days (for the dashboard)."""
    since = utcnow() - timedelta(days=14)
    ours = select(Communication.message_id).where(Communication.created_by == user_id,
                                                  Communication.message_id.is_not(None))
    return db.scalar(select(func.count()).select_from(Communication).where(
        Communication.direction == "inbound", Communication.created_at >= since,
        Communication.in_reply_to.in_(ours))) or 0
