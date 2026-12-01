"""Pipeline: stages, requirement pipelines, stage changes."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy import select

from app.modules.identity.deps import CurrentPrincipal, DbDep, require_permission
from app.modules.identity.principal import Principal
from app.modules.pipeline import service
from app.modules.pipeline.models import CandidateApplication, PipelineStage
from app.modules.pipeline.schemas import (
    AddCandidateIn,
    ApplicationOut,
    MoveIn,
    PipelineCandidateOut,
    PipelineStageOut,
    StageHistoryOut,
    application_stage,
)
from app.modules.requirements.service import user_names
from app.modules.talent.models import Candidate

router = APIRouter(tags=["pipeline"])

CanManage = Annotated[Principal, Depends(require_permission("application.manage"))]


def _applications_out(db: DbDep, apps: list[CandidateApplication]) -> list[ApplicationOut]:
    ids = [a.candidate_id for a in apps]
    candidates = {c.id: c for c in db.scalars(select(Candidate).where(Candidate.id.in_(ids)))}
    names = user_names(db, {a.recruiter_id for a in apps if a.recruiter_id})
    out = []
    for a in apps:
        c = candidates[a.candidate_id]
        out.append(ApplicationOut(
            id=a.id, stage=application_stage(a.stage), origin=a.origin, match_score=a.match_score,
            recruiter_name=names.get(a.recruiter_id) if a.recruiter_id else None,
            stage_changed_at=a.stage_changed_at, created_at=a.created_at,
            candidate=PipelineCandidateOut(id=c.id, code=c.code, full_name=c.full_name, current_title=c.current_title,
                                           current_employer=c.current_employer, current_location=c.current_location,
                                           total_exp_years=c.total_exp_years, notice_days=c.notice_days,
                                           do_not_contact=c.do_not_contact)))
    return out


@router.get("/pipeline/stages")
def list_stages(_: CurrentPrincipal, db: DbDep) -> list[PipelineStageOut]:
    return [application_stage(s) for s in service.stages(db)]


@router.get("/requirements/{requirement_id}/applications")
def requirement_pipeline(requirement_id: uuid.UUID, principal: CurrentPrincipal, db: DbDep) -> list[ApplicationOut]:
    return _applications_out(db, service.for_requirement(db, principal, requirement_id))


@router.post("/requirements/{requirement_id}/applications", status_code=status.HTTP_201_CREATED)
def add_candidate(requirement_id: uuid.UUID, body: AddCandidateIn, actor: CanManage, db: DbDep) -> ApplicationOut:
    app = service.add_to_requirement(db, actor, requirement_id, body.candidate_id, body.origin)
    db.refresh(app)
    return _applications_out(db, [app])[0]


@router.post("/applications/{application_id}/stage")
def move(application_id: uuid.UUID, body: MoveIn, actor: CanManage, db: DbDep) -> ApplicationOut:
    return _applications_out(db, [service.move(db, actor, application_id, body.stage, body.reason)])[0]


@router.get("/applications/{application_id}/history")
def history(application_id: uuid.UUID, principal: CurrentPrincipal, db: DbDep) -> list[StageHistoryOut]:
    rows = service.history(db, principal, application_id)
    stages = {s.id: s.name for s in db.scalars(select(PipelineStage))}
    names = user_names(db, {h.changed_by for h in rows if h.changed_by})
    return [StageHistoryOut(from_stage=stages.get(h.from_stage_id) if h.from_stage_id else None,
                            to_stage=stages[h.to_stage_id], reason=h.reason,
                            changed_by_name=names.get(h.changed_by) if h.changed_by else None,
                            changed_at=h.changed_at) for h in rows]
