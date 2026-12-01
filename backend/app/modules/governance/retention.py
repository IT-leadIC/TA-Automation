"""Retention (DPDP: keep personal data only as long as needed; ADR-024).

Three steps, each started by an administrator after seeing who it affects:
1. Candidates inactive for the set period are asked whether they want to stay in LeadIC's talent
   pool. The emails go out as one bulk batch, which a manager approves like any bulk email.
2. Anyone who answers, is updated, or is added to a requirement becomes active again.
3. Candidates still inactive when the grace period after the request ends are anonymised.

Candidates in an open pipeline are never touched.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, exists, func, or_, select, update
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.sql.elements import ColumnElement

from app.core import audit
from app.core.clock import utcnow
from app.core.errors import AppError, Conflict
from app.modules.comms import service as comms
from app.modules.comms.models import Communication
from app.modules.files.storage import Storage
from app.modules.governance import erasure
from app.modules.governance.settings import SecuritySettings
from app.modules.identity.principal import Principal
from app.modules.pipeline.models import CandidateApplication, PipelineStage
from app.modules.requirements.models import JobRequirement
from app.modules.talent.models import Candidate, CandidateConsent

BATCH = 200
RENEWAL_SUBJECT = "Would you like to stay in LeadIC's talent pool?"
RENEWAL_BODY = (
    "Hi {{candidate.first_name}},\n\n"
    "Some time ago you shared your profile with LeadIC Design for VLSI and semiconductor roles. "
    "We keep candidate details only while they are useful to you.\n\n"
    "If you would like us to keep your profile and tell you about suitable roles, please reply to this email "
    "(an updated resume is welcome). If we do not hear from you, we will remove your details from our "
    "recruitment system.\n\nRegards,\n{{recruiter.name}}\nLeadIC Design"
)


def last_activity() -> ColumnElement[Any]:
    """The latest sign of life for a candidate: an edit, a pipeline move, a reply or a consent."""
    app_activity = (select(func.max(CandidateApplication.updated_at))
                    .where(CandidateApplication.candidate_id == Candidate.id).scalar_subquery())
    reply = (select(func.max(Communication.created_at)).where(Communication.candidate_id == Candidate.id,
                                                             Communication.direction == "inbound").scalar_subquery())
    consent = (select(func.max(CandidateConsent.recorded_at)).where(CandidateConsent.candidate_id == Candidate.id,
                                                                    CandidateConsent.state == "granted")
               .scalar_subquery())
    return func.greatest(Candidate.updated_at, func.coalesce(app_activity, Candidate.created_at),
                         func.coalesce(reply, Candidate.created_at), func.coalesce(consent, Candidate.created_at))


def _in_open_pipeline() -> ColumnElement[bool]:
    return exists().where(
        CandidateApplication.candidate_id == Candidate.id,
        PipelineStage.id == CandidateApplication.stage_id, PipelineStage.category.in_(("open", "active")),
        JobRequirement.id == CandidateApplication.requirement_id,
        JobRequirement.status.in_(("active", "on_hold", "draft")))


def _base(s: SecuritySettings, now: datetime) -> tuple[Select[Any], ColumnElement[Any]]:
    seen = last_activity()
    cutoff = now - timedelta(days=30 * s.retention_inactive_months)
    stmt = (select(Candidate.id, Candidate.code, Candidate.full_name, seen.label("last_activity"))
            .where(Candidate.status == "active", seen < cutoff, ~_in_open_pipeline()))
    return stmt, seen


def due_for_renewal(db: DbSession, s: SecuritySettings, now: datetime | None = None, *,
                    limit: int | None = None) -> list[dict[str, object]]:
    now = now or utcnow()
    stmt, seen = _base(s, now)
    stmt = stmt.where(or_(Candidate.retention_notice_at.is_(None), Candidate.retention_notice_at < seen))
    return [dict(r._mapping) for r in db.execute(stmt.order_by(seen).limit(limit))]


def due_for_anonymisation(db: DbSession, s: SecuritySettings, now: datetime | None = None, *,
                          limit: int | None = None) -> list[dict[str, object]]:
    now = now or utcnow()
    stmt, seen = _base(s, now)
    stmt = stmt.where(Candidate.retention_notice_at.is_not(None),
                      Candidate.retention_notice_at <= now - timedelta(days=s.retention_grace_days),
                      and_(seen <= Candidate.retention_notice_at))
    return [dict(r._mapping) for r in db.execute(stmt.order_by(seen).limit(limit))]


@dataclass(frozen=True)
class RenewalResult:
    batch_id: uuid.UUID
    asked: int  # emails waiting for a manager's approval
    not_contactable: int  # no email or opted out: they move on to anonymisation after the grace period


def request_renewals(db: DbSession, actor: Principal, s: SecuritySettings) -> RenewalResult:
    if not s.retention_enabled:
        raise Conflict("Retention is switched off. Set the period and switch it on first.")
    due = due_for_renewal(db, s, limit=BATCH)
    batch, asked, skipped = uuid.uuid4(), 0, 0
    for row in due:
        cid = uuid.UUID(str(row["id"]))
        draft_id = None
        try:
            draft_id = comms.create_draft(db, actor, candidate_id=cid, channel="email", purpose="other",
                                          requirement_id=None, template_id=None, subject=RENEWAL_SUBJECT,
                                          body=RENEWAL_BODY, invite=None, ai_drafted=False,
                                          bulk_batch_id=batch).id
            comms.send(db, actor, draft_id)
            asked += 1
        except AppError:  # no email, opted out or "do not contact": nobody to ask
            db.rollback()
            if draft_id is not None:
                db.execute(update(Communication).where(Communication.id == draft_id).values(status="cancelled"))
            skipped += 1
        # The notice date is set without touching updated_at, which counts as activity.
        db.execute(update(Candidate).where(Candidate.id == cid)
                   .values(retention_notice_at=utcnow(), updated_at=Candidate.updated_at))
        db.commit()
    audit.record(db, "retention.renewals_requested", actor_id=actor.user_id, entity_type="settings",
                 after={"asked": asked, "not_contactable": skipped, "batch_id": str(batch)}, ip=actor.ip)
    db.commit()
    return RenewalResult(batch, asked, skipped)


def anonymise_due(db: DbSession, actor: Principal, s: SecuritySettings, storage: Storage, *, expected: int) -> int:
    """Anonymise everyone due. ``expected`` is the count the administrator saw in the dry run; if the
    list has changed since, nothing is done and they look again."""
    if not s.retention_enabled:
        raise Conflict("Retention is switched off. Set the period and switch it on first.")
    due = due_for_anonymisation(db, s)
    if len(due) != expected:
        raise Conflict(f"The list has changed since you looked ({len(due)} now, {expected} then). Check it again.")
    done = 0
    for row in due[:500]:
        cid = uuid.UUID(str(row["id"]))
        erasure.anonymise(db, actor, cid, storage,
                          reason=f"Retention: inactive {s.retention_inactive_months} months, no answer to the "
                                 f"renewal request within {s.retention_grace_days} days")
        done += 1
    audit.record(db, "retention.anonymised", actor_id=actor.user_id, entity_type="settings",
                 after={"count": done}, ip=actor.ip)
    db.commit()
    return done
