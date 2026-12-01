"""Security settings, roles, data-subject requests, retention, candidate data export, audit export."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core import audit
from app.core.errors import PermissionDenied
from app.modules.files.storage import Storage, get_storage
from app.modules.governance import erasure, requests, retention, roles
from app.modules.governance import settings as security
from app.modules.governance.models import DataSubjectRequest
from app.modules.identity.deps import DbDep, require_permission
from app.modules.identity.models import AuditLog, User
from app.modules.identity.principal import Principal
from app.modules.reports.export import safe
from app.modules.reports.metrics import period
from app.modules.talent.models import Candidate

router = APIRouter(tags=["governance"])
CanSettings = Annotated[Principal, Depends(require_permission("settings.manage"))]
CanRoles = Annotated[Principal, Depends(require_permission("role.manage"))]
CanPrivacy = Annotated[Principal, Depends(require_permission("privacy.manage"))]
CanAudit = Annotated[Principal, Depends(require_permission("audit.view"))]
StorageDep = Annotated[Storage, Depends(get_storage)]


# --- security settings ------------------------------------------------------------------------
@router.get("/admin/security", response_model=security.SecuritySettings)
def get_security(_: CanSettings, db: DbDep) -> security.SecuritySettings:
    return security.load(db)


@router.put("/admin/security", response_model=security.SecuritySettings)
def put_security(body: security.SecuritySettings, actor: CanSettings, db: DbDep) -> security.SecuritySettings:
    return security.save(db, actor, body)


# --- roles ------------------------------------------------------------------------------------
class RoleIn(BaseModel):
    code: str = Field(min_length=3, max_length=30)
    name: str = Field(min_length=2, max_length=80)
    permissions: list[str] = Field(default_factory=list, max_length=100)


class RoleUpdateIn(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=80)
    permissions: list[str] | None = Field(None, max_length=100)


class RoleDetailOut(BaseModel):
    code: str
    name: str
    is_system: bool
    permissions: list[str]
    members: int


def _role_out(db: DbDep, r: Any) -> RoleDetailOut:
    return RoleDetailOut(code=r.code, name=r.name, is_system=r.is_system,
                         permissions=sorted(p.code for p in r.permissions), members=roles.members(db, r))


@router.post("/admin/roles", response_model=RoleDetailOut, status_code=status.HTTP_201_CREATED)
def create_role(body: RoleIn, actor: CanRoles, db: DbDep) -> RoleDetailOut:
    return _role_out(db, roles.create(db, actor, code=body.code, name=body.name, permissions=body.permissions))


@router.patch("/admin/roles/{code}", response_model=RoleDetailOut)
def update_role(code: str, body: RoleUpdateIn, actor: CanRoles, db: DbDep) -> RoleDetailOut:
    return _role_out(db, roles.update(db, actor, code, name=body.name, permissions=body.permissions))


@router.delete("/admin/roles/{code}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role(code: str, actor: CanRoles, db: DbDep) -> None:
    roles.delete(db, actor, code)


# --- data-subject requests --------------------------------------------------------------------
Kind = Literal["access", "correction", "erasure", "consent_withdrawal", "grievance"]


class DsrIn(BaseModel):
    candidate_id: uuid.UUID | None = None
    kind: Kind
    received_on: date | None = None
    channel: str = Field(min_length=2, max_length=100)
    details: str | None = Field(None, max_length=3000)


class DsrUpdateIn(BaseModel):
    status: Literal["open", "in_progress", "completed", "rejected"] | None = None
    candidate_id: uuid.UUID | None = None
    assigned_to: uuid.UUID | None = None
    outcome: str | None = Field(None, max_length=3000)


class DsrOut(BaseModel):
    id: uuid.UUID
    candidate_id: uuid.UUID | None
    candidate_name: str | None
    candidate_code: str | None
    kind: str
    status: str
    received_on: date
    due_on: date
    overdue: bool
    channel: str
    details: str | None
    outcome: str | None
    assigned_to_name: str | None
    closed_at: datetime | None
    created_at: datetime


def _dsr_out(db: DbDep, r: DataSubjectRequest) -> DsrOut:
    c = db.get(Candidate, r.candidate_id) if r.candidate_id else None
    who = db.get(User, r.assigned_to) if r.assigned_to else None
    return DsrOut(id=r.id, candidate_id=r.candidate_id, candidate_name=c.full_name if c else None,
                  candidate_code=c.code if c else None, kind=r.kind, status=r.status, received_on=r.received_on,
                  due_on=r.due_on, overdue=r.status in requests.OPEN and r.due_on < date.today(),  # noqa: DTZ011
                  channel=r.channel, details=r.details, outcome=r.outcome,
                  assigned_to_name=who.full_name if who else None, closed_at=r.closed_at, created_at=r.created_at)


@router.get("/privacy/requests", response_model=list[DsrOut])
def list_requests(_: CanPrivacy, db: DbDep, open_only: bool = True) -> list[DsrOut]:
    return [_dsr_out(db, r) for r in requests.listing(db, open_only=open_only)]


@router.post("/privacy/requests", response_model=DsrOut, status_code=status.HTTP_201_CREATED)
def create_request(body: DsrIn, actor: CanPrivacy, db: DbDep) -> DsrOut:
    return _dsr_out(db, requests.create(db, actor, candidate_id=body.candidate_id, kind=body.kind,
                                        received_on=body.received_on, channel=body.channel, details=body.details))


@router.patch("/privacy/requests/{request_id}", response_model=DsrOut)
def update_request(request_id: uuid.UUID, body: DsrUpdateIn, actor: CanPrivacy, db: DbDep) -> DsrOut:
    return _dsr_out(db, requests.update(db, actor, request_id, status=body.status, candidate_id=body.candidate_id,
                                        assigned_to=body.assigned_to, outcome=body.outcome))


@router.post("/privacy/requests/{request_id}/withdraw-consent", response_model=DsrOut)
def withdraw_consent(request_id: uuid.UUID, actor: CanPrivacy, db: DbDep) -> DsrOut:
    return _dsr_out(db, requests.withdraw_consent(db, actor, request_id))


@router.post("/privacy/requests/{request_id}/erase", response_model=DsrOut)
def erase(request_id: uuid.UUID, actor: CanPrivacy, db: DbDep, storage: StorageDep) -> DsrOut:
    return _dsr_out(db, requests.erase(db, actor, request_id, storage))


@router.get("/privacy/candidates/{candidate_id}/export", response_class=Response,
            responses={200: {"content": {"application/json": {}}}})
def export_candidate(candidate_id: uuid.UUID, actor: CanPrivacy, db: DbDep) -> Response:
    data = erasure.export(db, actor, candidate_id)
    code = data["profile"].get("code", "candidate")
    return Response(json.dumps(data, indent=2, ensure_ascii=False), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{code}-personal-data.json"'})


# --- retention --------------------------------------------------------------------------------
class RetentionRow(BaseModel):
    id: uuid.UUID
    code: str
    full_name: str
    last_activity: datetime


class RetentionOut(BaseModel):
    settings: security.SecuritySettings
    renewal_due: int
    anonymise_due: int
    renewal_sample: list[RetentionRow]
    anonymise_sample: list[RetentionRow]


class RenewalOut(BaseModel):
    batch_id: uuid.UUID
    asked: int
    not_contactable: int


class AnonymiseIn(BaseModel):
    expected: int = Field(ge=1)


@router.get("/privacy/retention", response_model=RetentionOut)
def retention_preview(_: CanPrivacy, db: DbDep) -> RetentionOut:
    s = security.load(db)
    renew, anon = retention.due_for_renewal(db, s), retention.due_for_anonymisation(db, s)
    return RetentionOut(settings=s, renewal_due=len(renew), anonymise_due=len(anon),
                        renewal_sample=[RetentionRow.model_validate(r) for r in renew[:50]],
                        anonymise_sample=[RetentionRow.model_validate(r) for r in anon[:50]])


@router.post("/privacy/retention/renewals", response_model=RenewalOut)
def retention_renewals(actor: CanPrivacy, db: DbDep) -> RenewalOut:
    r = retention.request_renewals(db, actor, security.load(db))
    return RenewalOut(batch_id=r.batch_id, asked=r.asked, not_contactable=r.not_contactable)


@router.post("/privacy/retention/anonymise")
def retention_anonymise(body: AnonymiseIn, actor: CanPrivacy, db: DbDep, storage: StorageDep) -> dict[str, int]:
    if not actor.can("candidate.erase"):
        raise PermissionDenied("Anonymisation needs the candidate.erase permission.")
    return {"anonymised": retention.anonymise_due(db, actor, security.load(db), storage, expected=body.expected)}


# --- audit export -----------------------------------------------------------------------------
@router.get("/admin/audit/export", response_class=Response, responses={200: {"content": {"text/csv": {}}}})
def audit_export(actor: CanAudit, db: DbDep, start: date, end: date,
                 action: Annotated[str | None, Query(max_length=80)] = None) -> Response:
    p = period(start, end)
    stmt = (select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.actor_id)
            .where(AuditLog.at >= p.since, AuditLog.at < p.until).order_by(AuditLog.at).limit(100_000))
    if action:
        stmt = stmt.where(AuditLog.action == action)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["at", "actor", "action", "entity_type", "entity_id", "before", "after", "ip"])
    for a, email in db.execute(stmt):
        w.writerow([safe(x) for x in (a.at.isoformat(), email or "system", a.action, a.entity_type or "",
                                      str(a.entity_id or ""), json.dumps(a.before) if a.before else "",
                                      json.dumps(a.after) if a.after else "", str(a.ip or ""))])
    audit.record(db, "audit.exported", actor_id=actor.user_id, entity_type="audit",
                 after={"start": p.start.isoformat(), "end": p.end.isoformat(), "action": action}, ip=actor.ip)
    db.commit()
    return Response(("﻿" + buf.getvalue()).encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="audit-{p.start}-{p.end}.csv"'})
