"""Job requirement use cases. Every read goes through ``visible_requirements`` (scoping)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import today_local, utcnow
from app.core.errors import AppError, Conflict, NotFound, Unprocessable, check_version
from app.modules.clients.models import Client
from app.modules.files import service as files
from app.modules.files.extract import extract_text
from app.modules.files.scanner import Scanner
from app.modules.files.storage import Storage
from app.modules.identity.models import Permission, User, role_permissions, user_roles
from app.modules.identity.principal import Principal
from app.modules.notifications import service as notices
from app.modules.requirements import rules
from app.modules.requirements.models import (
    JobRequirement,
    RequirementAssignment,
    RequirementDocument,
    RequirementSkill,
    RequirementStatusHistory,
)
from app.modules.requirements.scoping import visible_requirements
from app.modules.taxonomy.models import Skill, VlsiDomain

# Fields a manager edits directly (status, code and audit fields are managed by the service).
FIELDS = (
    "client_id", "title", "priority", "domain_id", "subdomain_id", "exp_min", "exp_max", "ctc_min", "ctc_max",
    "locations", "work_mode", "employment_type", "vacancies", "notice_max_days", "education", "deadline",
    "sourcing_target", "jd_text", "internal_notes",
)


class NotEditable(AppError):
    status_code, code, title = 409, "not_editable", "Closed or cancelled requirements cannot be edited"


# --- reading ---------------------------------------------------------------------------
def get_visible(db: DbSession, principal: Principal, requirement_id: uuid.UUID, *,
                for_update: bool = False) -> JobRequirement:
    stmt = select(JobRequirement).where(JobRequirement.id == requirement_id, visible_requirements(principal))
    if for_update:
        stmt = stmt.with_for_update(of=JobRequirement)
    req = db.scalars(stmt).unique().one_or_none()
    if req is None:
        raise NotFound("Requirement not found.")
    return req


@dataclass(frozen=True, slots=True)
class ListFilters:
    status: Sequence[str] | None = None
    client_id: uuid.UUID | None = None
    priority: str | None = None
    q: str | None = None
    assigned_to_me: bool = False


def list_requirements(db: DbSession, principal: Principal, f: ListFilters, *, limit: int,
                      offset: int) -> tuple[list[JobRequirement], int]:
    stmt = select(JobRequirement).where(visible_requirements(principal))
    if f.status:
        stmt = stmt.where(JobRequirement.status.in_(f.status))
    if f.client_id:
        stmt = stmt.where(JobRequirement.client_id == f.client_id)
    if f.priority:
        stmt = stmt.where(JobRequirement.priority == f.priority)
    if f.q:
        term = f"%{f.q.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(JobRequirement.title).like(term),
                              func.lower(JobRequirement.code).like(term)))
    if f.assigned_to_me:
        mine = select(RequirementAssignment.requirement_id).where(
            RequirementAssignment.recruiter_id == principal.user_id, RequirementAssignment.unassigned_at.is_(None))
        stmt = stmt.where(JobRequirement.id.in_(mine))
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    priority_rank = func.array_position(text("ARRAY['critical','high','medium','low']::varchar[]"),
                                        JobRequirement.priority)
    rows = db.scalars(stmt.order_by(priority_rank, JobRequirement.deadline.asc().nulls_last(),
                                    JobRequirement.created_at.desc()).limit(limit).offset(offset)).unique()
    return list(rows), total


def user_names(db: DbSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    # Explicit comprehension: dict(result) would treat the Result as a mapping (it has .keys()).
    rows = db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).tuples()
    return {user_id: name for user_id, name in rows}


def domain_names(db: DbSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = db.execute(select(VlsiDomain.id, VlsiDomain.name).where(VlsiDomain.id.in_(ids))).tuples()
    return {domain_id: name for domain_id, name in rows}


def documents(db: DbSession, requirement_id: uuid.UUID) -> list[RequirementDocument]:
    return list(db.scalars(select(RequirementDocument).where(RequirementDocument.requirement_id == requirement_id)
                           .order_by(RequirementDocument.created_at.desc())).unique())


def history(db: DbSession, requirement_id: uuid.UUID) -> list[RequirementStatusHistory]:
    return list(db.scalars(select(RequirementStatusHistory)
                           .where(RequirementStatusHistory.requirement_id == requirement_id)
                           .order_by(RequirementStatusHistory.changed_at, RequirementStatusHistory.id)))


# --- validation ------------------------------------------------------------------------
def _validate(db: DbSession, values: dict[str, Any]) -> None:
    client = db.get(Client, values["client_id"]) if values.get("client_id") else None
    if values.get("client_id") and client is None:
        raise NotFound("Client not found.")
    domain_id, sub_id = values.get("domain_id"), values.get("subdomain_id")
    if domain_id:
        domain = db.get(VlsiDomain, domain_id)
        if domain is None or domain.parent_id is not None:
            raise Unprocessable("Choose a top-level VLSI domain.")
    if sub_id:
        sub = db.get(VlsiDomain, sub_id)
        if sub is None or sub.parent_id is None or sub.parent_id != domain_id:
            raise Unprocessable("The subdomain does not belong to the chosen domain.")
    for low, high, label in (("exp_min", "exp_max", "experience"), ("ctc_min", "ctc_max", "CTC")):
        lo, hi = values.get(low), values.get(high)
        if lo is not None and hi is not None and Decimal(lo) > Decimal(hi):
            raise Unprocessable(f"The minimum {label} is higher than the maximum.")


def _set_skills(db: DbSession, req: JobRequirement, skills: list[dict[str, Any]]) -> None:
    ids = [s["skill_id"] for s in skills]
    found = set(db.scalars(select(Skill.id).where(Skill.id.in_(ids), Skill.is_active.is_(True))))
    missing = set(ids) - found
    if missing:
        raise NotFound("Some skills were not found or are no longer active.")
    req.skills = [RequirementSkill(skill_id=s["skill_id"], importance=s["importance"], min_years=s.get("min_years"))
                  for s in skills]


def _record_status(db: DbSession, req: JobRequirement, old: str | None, new: str, actor: Principal,
                   reason: str | None) -> None:
    db.add(RequirementStatusHistory(requirement_id=req.id, from_status=old, to_status=new,
                                    reason=reason, changed_by=actor.user_id))


# --- create / edit ---------------------------------------------------------------------
def create_requirement(db: DbSession, actor: Principal, values: dict[str, Any],
                       skills: list[dict[str, Any]]) -> JobRequirement:
    _validate(db, values)
    year = utcnow().year
    number = db.scalar(text("SELECT nextval('requirement_code_seq')"))
    req = JobRequirement(code=f"REQ-{year}-{number:04d}", status="draft", created_by=actor.user_id,
                         **{k: v for k, v in values.items() if k in FIELDS})
    db.add(req)
    db.flush()
    _set_skills(db, req, skills)
    _record_status(db, req, None, "draft", actor, None)
    audit.record(db, "requirement.created", actor_id=actor.user_id, entity_type="requirement", entity_id=req.id,
                 after={"ref": req.code, "client_id": str(req.client_id)}, ip=actor.ip)
    db.commit()
    return req


def update_requirement(db: DbSession, actor: Principal, requirement_id: uuid.UUID, version: int,
                       changes: dict[str, Any], skills: list[dict[str, Any]] | None) -> JobRequirement:
    req = get_visible(db, actor, requirement_id, for_update=True)
    check_version(req.version, version)
    if req.status not in rules.EDITABLE:
        raise NotEditable()
    merged = {k: changes.get(k, getattr(req, k)) for k in FIELDS}
    _validate(db, merged)
    changed = [k for k in FIELDS if k in changes and getattr(req, k) != changes[k]]
    for key in changed:
        setattr(req, key, changes[key])
    if skills is not None:
        before = {(s.skill_id, s.importance, s.min_years) for s in req.skills}
        after = {(s["skill_id"], s["importance"], s.get("min_years")) for s in skills}
        if before != after:
            _set_skills(db, req, skills)
            changed.append("skills")
    if req.status in rules.WORKING:  # a live requirement must stay complete
        _require_ready(db, req)
    if changed:
        req.version += 1
        audit.record(db, "requirement.updated", actor_id=actor.user_id, entity_type="requirement",
                     entity_id=req.id, after={"fields": changed}, ip=actor.ip)
    db.commit()
    return req


# --- status ----------------------------------------------------------------------------
def _active_recruiters(req: JobRequirement) -> int:
    return sum(1 for a in req.assignments if a.unassigned_at is None)


def _require_ready(db: DbSession, req: JobRequirement) -> None:
    db.flush()
    db.refresh(req, ["skills", "assignments"])
    client = db.get(Client, req.client_id)
    problems = rules.activation_problems(rules.ReadinessInput(
        client_active=client is not None and client.status == "active",
        title=req.title, domain_set=req.domain_id is not None, exp_min=req.exp_min, exp_max=req.exp_max,
        mandatory_skills=sum(1 for s in req.skills if s.importance == "mandatory"),
        active_recruiters=_active_recruiters(req), deadline=None if req.activated_at else req.deadline,
        today=today_local(),
    ))
    if problems:
        raise Unprocessable(" ".join(problems), extra={"problems": problems})


def change_status(db: DbSession, actor: Principal, requirement_id: uuid.UUID, target: str,
                  reason: str | None) -> JobRequirement:
    req = get_visible(db, actor, requirement_id, for_update=True)
    current = req.status
    if not rules.can_transition(current, target):
        raise Conflict(f"A requirement that is {current.replace('_', ' ')} cannot be moved to "
                       f"{target.replace('_', ' ')}.")
    reason = (reason or "").strip() or None
    if rules.needs_reason(current, target) and not reason:
        raise Unprocessable("Give a reason for this change.")
    if target == "active":
        _require_ready(db, req)
    now = utcnow()
    req.status = target
    if target == "active" and req.activated_at is None:
        req.activated_at, req.activated_by = now, actor.user_id
    if target in ("closed", "cancelled"):
        req.closed_at = now
    elif current == "closed":
        req.closed_at = None
    req.version += 1
    _record_status(db, req, current, target, actor, reason)
    audit.record(db, "requirement.status_changed", actor_id=actor.user_id, entity_type="requirement",
                 entity_id=req.id, before={"status": current}, after={"status": target}, ip=actor.ip)
    db.commit()
    return req


# --- assignments -----------------------------------------------------------------------
def assignable_users(db: DbSession) -> list[User]:
    """Active users who can work on assigned requirements (have requirement.view_assigned)."""
    can_work = (select(user_roles.c.user_id)
                .join(role_permissions, role_permissions.c.role_id == user_roles.c.role_id)
                .join(Permission, Permission.id == role_permissions.c.permission_id)
                .where(Permission.code == "requirement.view_assigned"))
    return list(db.scalars(select(User).where(User.is_active.is_(True), User.id.in_(can_work))
                           .order_by(User.full_name)))


def _current_assignment(req: JobRequirement, assignment_id: uuid.UUID) -> RequirementAssignment:
    for a in req.assignments:
        if a.id == assignment_id and a.unassigned_at is None:
            return a
    raise NotFound("Assignment not found.")


def assign(db: DbSession, actor: Principal, requirement_id: uuid.UUID, *, recruiter_id: uuid.UUID, is_lead: bool,
           sourcing_target: int | None, submission_target: int | None) -> RequirementAssignment:
    req = get_visible(db, actor, requirement_id, for_update=True)
    if req.status not in rules.EDITABLE:
        raise NotEditable()
    if recruiter_id not in {u.id for u in assignable_users(db)}:
        raise Unprocessable("This person cannot be assigned: they are inactive or their role cannot work on "
                            "requirements.")
    if any(a.recruiter_id == recruiter_id and a.unassigned_at is None for a in req.assignments):
        raise Conflict("This recruiter is already assigned.")
    if is_lead:
        _clear_lead(db, req.id)
    assignment = RequirementAssignment(requirement_id=req.id, recruiter_id=recruiter_id, is_lead=is_lead,
                                       sourcing_target=sourcing_target, submission_target=submission_target,
                                       assigned_by=actor.user_id)
    db.add(assignment)
    db.flush()
    audit.record(db, "requirement.recruiter_assigned", actor_id=actor.user_id, entity_type="requirement",
                 entity_id=req.id, after={"recruiter_id": str(recruiter_id), "lead": is_lead}, ip=actor.ip)
    notices.notify(db, "requirement.assigned", [recruiter_id], title=f"New assignment: {req.title} ({req.code})",
                   body=f"{req.client.name}." + (" You are the lead recruiter." if is_lead else ""),
                   link=f"/requirements/{req.id}", key=f"assigned:{assignment.id}", exclude=actor.user_id)
    db.commit()
    return assignment


def _clear_lead(db: DbSession, requirement_id: uuid.UUID) -> None:
    db.execute(update(RequirementAssignment)
               .where(RequirementAssignment.requirement_id == requirement_id,
                      RequirementAssignment.unassigned_at.is_(None))
               .values(is_lead=False))


def update_assignment(db: DbSession, actor: Principal, requirement_id: uuid.UUID, assignment_id: uuid.UUID,
                      changes: dict[str, Any]) -> RequirementAssignment:
    req = get_visible(db, actor, requirement_id, for_update=True)
    assignment = _current_assignment(req, assignment_id)
    if changes.get("is_lead"):
        _clear_lead(db, req.id)
        db.refresh(assignment)
    for key in ("is_lead", "sourcing_target", "submission_target"):
        if key in changes:
            setattr(assignment, key, changes[key])
    audit.record(db, "requirement.assignment_updated", actor_id=actor.user_id, entity_type="requirement",
                 entity_id=req.id, after={"assignment_id": str(assignment.id), "fields": sorted(changes)}, ip=actor.ip)
    db.commit()
    return assignment


def unassign(db: DbSession, actor: Principal, requirement_id: uuid.UUID, assignment_id: uuid.UUID) -> None:
    req = get_visible(db, actor, requirement_id, for_update=True)
    assignment = _current_assignment(req, assignment_id)
    if req.status in rules.WORKING and _active_recruiters(req) == 1:
        raise Conflict("This is the only recruiter on a live requirement. Assign someone else first, "
                       "or put the requirement on hold.")
    assignment.unassigned_at, assignment.unassigned_by = utcnow(), actor.user_id
    audit.record(db, "requirement.recruiter_unassigned", actor_id=actor.user_id, entity_type="requirement",
                 entity_id=req.id, after={"recruiter_id": str(assignment.recruiter_id)}, ip=actor.ip)
    db.commit()


# --- documents -------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class UploadedJd:
    document: RequirementDocument
    extracted_text: str
    applied_to_requirement: bool


def upload_jd(db: DbSession, actor: Principal, requirement_id: uuid.UUID, storage: Storage, scanner: Scanner, *,
              data: bytes, filename: str | None, max_bytes: int) -> UploadedJd:
    req = get_visible(db, actor, requirement_id, for_update=True)
    if req.status not in rules.EDITABLE:
        raise NotEditable()
    accepted = files.accept_upload(db, storage, scanner, data=data, filename=filename, max_bytes=max_bytes,
                                   uploaded_by=actor.user_id)
    doc = RequirementDocument(requirement_id=req.id, file_id=accepted.file.id, kind="jd", uploaded_by=actor.user_id)
    db.add(doc)
    extracted = extract_text(accepted.data, accepted.file.media_type)
    applied = bool(extracted) and not (req.jd_text or "").strip()
    if applied:  # fill an empty JD field; never overwrite text a manager already wrote
        req.jd_text = extracted
        req.version += 1
    audit.record(db, "requirement.document_uploaded", actor_id=actor.user_id, entity_type="requirement",
                 entity_id=req.id, after={"file_id": str(accepted.file.id), "scan": accepted.file.scan_status,
                                          "text_applied": applied}, ip=actor.ip)
    db.commit()
    db.refresh(doc)
    return UploadedJd(doc, extracted, applied)


def get_document(db: DbSession, principal: Principal, requirement_id: uuid.UUID,
                 document_id: uuid.UUID) -> RequirementDocument:
    get_visible(db, principal, requirement_id)
    doc = db.get(RequirementDocument, document_id)
    if doc is None or doc.requirement_id != requirement_id:
        raise NotFound("Document not found.")
    return doc
