"""Applications (candidate ↔ requirement) and stage changes."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import utcnow
from app.core.errors import Conflict, NotFound, PermissionDenied, Unprocessable
from app.modules.clients.models import Client
from app.modules.identity.principal import Principal
from app.modules.pipeline.models import CandidateApplication, CandidateStatusHistory, PipelineStage
from app.modules.pipeline.stages import CLOSED_CATEGORIES, FIRST_STAGE
from app.modules.requirements import service as requirements
from app.modules.requirements.models import JobRequirement
from app.modules.requirements.rules import WORKING
from app.modules.requirements.scoping import visible_requirements
from app.modules.talent.models import Candidate


def stages(db: DbSession) -> list[PipelineStage]:
    return list(db.scalars(select(PipelineStage).where(PipelineStage.is_active.is_(True))
                           .order_by(PipelineStage.sort_order)))


def _stage(db: DbSession, code: str) -> PipelineStage:
    stage = db.scalar(select(PipelineStage).where(PipelineStage.code == code, PipelineStage.is_active.is_(True)))
    if stage is None:
        raise NotFound(f"Unknown stage '{code}'.")
    return stage


def _visible_application(db: DbSession, principal: Principal, application_id: uuid.UUID,
                         for_update: bool = False) -> CandidateApplication:
    stmt = (select(CandidateApplication)
            .join(JobRequirement, JobRequirement.id == CandidateApplication.requirement_id)
            .where(CandidateApplication.id == application_id, visible_requirements(principal)))
    if for_update:
        stmt = stmt.with_for_update(of=CandidateApplication)
    app = db.scalars(stmt).unique().one_or_none()
    if app is None:
        raise NotFound("Application not found.")
    return app


def add_to_requirement(db: DbSession, actor: Principal, requirement_id: uuid.UUID, candidate_id: uuid.UUID,
                       origin: str) -> CandidateApplication:
    req = requirements.get_visible(db, actor, requirement_id)
    if req.status not in WORKING:
        raise Conflict("Candidates can be added only to active or on-hold requirements.")
    candidate = db.get(Candidate, candidate_id)
    if candidate is None or candidate.status != "active":
        raise NotFound("Candidate not found.")
    # The application's recruiter: the person adding it if they work on the requirement,
    # otherwise the lead recruiter (managers add candidates on a recruiter's behalf).
    current = [a for a in req.assignments if a.unassigned_at is None]
    if any(a.recruiter_id == actor.user_id for a in current):
        recruiter_id = actor.user_id
    else:
        lead = next((a for a in current if a.is_lead), current[0] if current else None)
        recruiter_id = lead.recruiter_id if lead else actor.user_id
    first = _stage(db, FIRST_STAGE)
    from app.modules.matching.service import score_pair  # deferred: matching imports pipeline models

    match, _profile = score_pair(db, req, candidate)
    app = CandidateApplication(candidate_id=candidate.id, requirement_id=req.id, stage_id=first.id,
                               recruiter_id=recruiter_id, origin=origin, created_by=actor.user_id,
                               match_score=Decimal(str(match.overall)))
    db.add(app)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("This candidate is already in this requirement's pipeline.") from exc
    db.add(CandidateStatusHistory(application_id=app.id, from_stage_id=None, to_stage_id=first.id,
                                  changed_by=actor.user_id, reason=f"Added ({origin})"))
    audit.record(db, "application.created", actor_id=actor.user_id, entity_type="application", entity_id=app.id,
                 after={"candidate_id": str(candidate.id), "requirement_id": str(req.id), "origin": origin},
                 ip=actor.ip)
    db.commit()
    return app


def move(db: DbSession, actor: Principal, application_id: uuid.UUID, stage_code: str,
         reason: str | None) -> CandidateApplication:
    app = _visible_application(db, actor, application_id, for_update=True)
    transition(db, actor, app, stage_code, reason)
    db.commit()
    db.refresh(app)
    return app


def transition(db: DbSession, actor: Principal, app: CandidateApplication, stage_code: str, reason: str | None,
               *, workflow: bool = False) -> PipelineStage:
    """Change the stage and record history. The caller commits. ``workflow`` = called by a hiring step
    that already enforced its own approval, so the stage's permission is not checked again."""
    req = db.get(JobRequirement, app.requirement_id)
    if req is not None and req.status == "cancelled":
        raise Conflict("The requirement is cancelled; its pipeline can no longer change.")
    target = _stage(db, stage_code)
    if target.id == app.stage_id:
        if workflow:
            return target
        raise Conflict("The candidate is already at this stage.")
    if not workflow and target.required_permission and not actor.can(target.required_permission):
        raise PermissionDenied(f"Moving a candidate to '{target.name}' needs approval rights.")
    reason = (reason or "").strip() or None
    if target.category in CLOSED_CATEGORIES - {"success"} and not reason:
        raise Unprocessable(f"Give a reason for moving the candidate to '{target.name}'.")
    old = app.stage_id
    app.stage_id, app.stage_changed_at, app.version = target.id, utcnow(), app.version + 1
    app.stage = target
    db.add(CandidateStatusHistory(application_id=app.id, from_stage_id=old, to_stage_id=target.id,
                                  changed_by=actor.user_id, reason=reason))
    audit.record(db, "application.stage_changed", actor_id=actor.user_id, entity_type="application",
                 entity_id=app.id, after={"to": target.code}, ip=actor.ip)
    return target


def visible_application(db: DbSession, principal: Principal, application_id: uuid.UUID,
                        for_update: bool = False) -> CandidateApplication:
    return _visible_application(db, principal, application_id, for_update)


def for_requirement(db: DbSession, principal: Principal, requirement_id: uuid.UUID) -> list[CandidateApplication]:
    requirements.get_visible(db, principal, requirement_id)
    return list(db.scalars(select(CandidateApplication).where(CandidateApplication.requirement_id == requirement_id)
                           .order_by(CandidateApplication.stage_changed_at.desc())).unique())


@dataclass(frozen=True, slots=True)
class CandidateApplicationView:
    application: CandidateApplication
    requirement_code: str
    requirement_title: str
    client_name: str
    requirement_status: str
    requirement_visible: bool


def for_candidate(db: DbSession, principal: Principal, candidate_id: uuid.UUID) -> list[CandidateApplicationView]:
    """Every requirement the candidate has been considered for (specification section 7: recruiters
    see previous requirement, client and status). Links are enabled only for visible requirements.
    Includes applications left on profiles merged into this one (merge conflicts)."""
    merged_in = select(Candidate.id).where(Candidate.merged_into_id == candidate_id)
    rows = db.execute(
        select(CandidateApplication, JobRequirement.code, JobRequirement.title, Client.name, JobRequirement.status)
        .join(JobRequirement, JobRequirement.id == CandidateApplication.requirement_id)
        .join(Client, Client.id == JobRequirement.client_id)
        .where(or_(CandidateApplication.candidate_id == candidate_id, CandidateApplication.candidate_id.in_(merged_in)))
        .order_by(CandidateApplication.created_at.desc())
    ).unique().all()
    visible = set(db.scalars(select(JobRequirement.id).where(
        JobRequirement.id.in_([r[0].requirement_id for r in rows]), visible_requirements(principal))))
    return [CandidateApplicationView(app, code, title, client, status, app.requirement_id in visible)
            for app, code, title, client, status in rows]


def history(db: DbSession, principal: Principal, application_id: uuid.UUID) -> list[CandidateStatusHistory]:
    _visible_application(db, principal, application_id)
    return list(db.scalars(select(CandidateStatusHistory)
                           .where(CandidateStatusHistory.application_id == application_id)
                           .order_by(CandidateStatusHistory.changed_at, CandidateStatusHistory.id)))
