"""Data-subject request workflow: record, assign, act, close (DPDP Act 2023, ADR-024)."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import utcnow
from app.core.errors import Conflict, NotFound, PermissionDenied, Unprocessable
from app.modules.files.storage import Storage
from app.modules.governance import erasure
from app.modules.governance.models import DataSubjectRequest
from app.modules.governance.settings import load
from app.modules.identity.principal import Principal
from app.modules.talent.models import CONSENT_PURPOSES, Candidate, CandidateConsent

OPEN = ("open", "in_progress")


def _audit(db: DbSession, actor: Principal, action: str, r: DataSubjectRequest, **after: object) -> None:
    audit.record(db, action, actor_id=actor.user_id, entity_type="data_subject_request", entity_id=r.id,
                 after={"kind": r.kind, "status": r.status, **after}, ip=actor.ip)


def create(db: DbSession, actor: Principal, *, candidate_id: uuid.UUID | None, kind: str, received_on: date | None,
           channel: str, details: str | None) -> DataSubjectRequest:
    if candidate_id is not None and db.get(Candidate, candidate_id) is None:
        raise NotFound("Candidate not found.")
    received = received_on or date.today()  # noqa: DTZ011
    if received > date.today() + timedelta(days=1):  # noqa: DTZ011
        raise Unprocessable("The date received cannot be in the future.")
    r = DataSubjectRequest(candidate_id=candidate_id, kind=kind, received_on=received,
                           due_on=received + timedelta(days=load(db).dsr_due_days), channel=channel.strip(),
                           details=details, assigned_to=actor.user_id, created_by=actor.user_id)
    db.add(r)
    db.flush()
    _audit(db, actor, "dsr.created", r)
    db.commit()
    return r


def get(db: DbSession, request_id: uuid.UUID, *, for_update: bool = False) -> DataSubjectRequest:
    stmt = select(DataSubjectRequest).where(DataSubjectRequest.id == request_id)
    r = db.scalar(stmt.with_for_update() if for_update else stmt)
    if r is None:
        raise NotFound("Request not found.")
    return r


def listing(db: DbSession, *, open_only: bool) -> list[DataSubjectRequest]:
    stmt = select(DataSubjectRequest)
    if open_only:
        stmt = stmt.where(DataSubjectRequest.status.in_(OPEN))
    return list(db.scalars(stmt.order_by(DataSubjectRequest.due_on, DataSubjectRequest.created_at).limit(500)))


def update(db: DbSession, actor: Principal, request_id: uuid.UUID, *, status: str | None,
           candidate_id: uuid.UUID | None, assigned_to: uuid.UUID | None, outcome: str | None) -> DataSubjectRequest:
    r = get(db, request_id, for_update=True)
    if r.status not in OPEN:
        raise Conflict("This request is closed.")
    if candidate_id is not None:
        if db.get(Candidate, candidate_id) is None:
            raise NotFound("Candidate not found.")
        r.candidate_id = candidate_id
    if assigned_to is not None:
        r.assigned_to = assigned_to
    if outcome is not None:
        r.outcome = outcome
    if status is not None:
        if status in ("completed", "rejected"):
            if not (r.outcome or "").strip():
                raise Unprocessable("Record the outcome before closing the request.")
            r.closed_at, r.closed_by = utcnow(), actor.user_id
        r.status = status
    _audit(db, actor, "dsr.updated", r)
    db.commit()
    return r


def _candidate(r: DataSubjectRequest) -> uuid.UUID:
    if r.candidate_id is None:
        raise Unprocessable("Link the request to the candidate's profile first.")
    return r.candidate_id


def withdraw_consent(db: DbSession, actor: Principal, request_id: uuid.UUID) -> DataSubjectRequest:
    r = get(db, request_id, for_update=True)
    cid = _candidate(r)
    c = db.get(Candidate, cid)
    if c is None:
        raise NotFound("Candidate not found.")
    for purpose in CONSENT_PURPOSES:
        db.add(CandidateConsent(candidate_id=cid, purpose=purpose, channel="any", state="withdrawn",
                                evidence="Data-subject request", recorded_by=actor.user_id))
    c.do_not_contact = True
    r.status = "in_progress" if r.status == "open" else r.status
    _audit(db, actor, "dsr.consent_withdrawn", r)
    db.commit()
    return r


def erase(db: DbSession, actor: Principal, request_id: uuid.UUID, storage: Storage) -> DataSubjectRequest:
    if not actor.can("candidate.erase"):
        raise PermissionDenied("Erasure needs the candidate.erase permission.")
    r = get(db, request_id)
    if r.kind != "erasure":
        raise Conflict("Only an erasure request removes the candidate's data.")
    cid = _candidate(r)
    erasure.anonymise(db, actor, cid, storage, reason="Erasure request from the candidate")
    r = get(db, request_id, for_update=True)
    r.status, r.closed_at, r.closed_by = "completed", utcnow(), actor.user_id
    r.outcome = r.outcome or "The candidate's personal data was anonymised."
    _audit(db, actor, "dsr.erased", r)
    db.commit()
    return r
