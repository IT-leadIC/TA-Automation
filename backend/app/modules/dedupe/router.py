"""Duplicate review and merging: /api/v1/duplicates/*, /merges/*, /candidates/{id}/duplicates."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.core import audit
from app.core.clock import utcnow
from app.core.errors import Conflict, NotFound, Unprocessable
from app.modules.dedupe import merge as merging
from app.modules.dedupe import service
from app.modules.dedupe.models import OPEN_STATUSES, CandidateMergeHistory, DuplicateReviewCase
from app.modules.identity.deps import DbDep, require_permission
from app.modules.identity.principal import Principal
from app.modules.pipeline.models import CandidateApplication
from app.modules.requirements.service import user_names
from app.modules.talent.models import Candidate, CandidateNote, CandidateResume
from app.modules.talent.router import candidate_out
from app.modules.talent.schemas import CandidateOut
from app.modules.talent.service import FIELDS

router = APIRouter(tags=["duplicates"])

CanView = Annotated[Principal, Depends(require_permission("candidate.view"))]
CanReview = Annotated[Principal, Depends(require_permission("duplicate.review"))]
CanMerge = Annotated[Principal, Depends(require_permission("duplicate.merge"))]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PersonOut(BaseModel):
    id: uuid.UUID
    code: str
    full_name: str
    current_title: str | None
    current_employer: str | None
    current_location: str | None
    status: str


class ReasonOut(BaseModel):
    signal: str
    detail: str
    points: int


class CaseOut(BaseModel):
    id: uuid.UUID
    classification: str
    confidence: Decimal
    status: str
    reasons: list[ReasonOut]
    review_note: str | None
    reviewed_by_name: str | None
    reviewed_at: datetime | None
    created_at: datetime
    a: PersonOut
    b: PersonOut


class CasePageOut(BaseModel):
    items: list[CaseOut]
    total: int


class CountsOut(BaseModel):
    exact: int
    high: int
    medium: int
    low: int
    open: int


class ProfileStats(BaseModel):
    applications: int
    resumes: int
    notes: int


class CaseDetailOut(BaseModel):
    case: CaseOut
    a: CandidateOut
    b: CandidateOut
    a_stats: ProfileStats
    b_stats: ProfileStats
    mergeable_fields: list[str]


# Reviewer decision (verb) -> stored case status.
DECISION_STATUS = {"keep_separate": "kept_separate", "investigating": "investigating", "open": "open"}


class DecisionIn(_In):
    decision: Literal["keep_separate", "investigating", "open"]
    note: str | None = Field(None, max_length=1000)


class MergeIn(_In):
    master_id: uuid.UUID
    field_choices: dict[str, Literal["master", "merged"]] = Field(default_factory=dict)
    note: str | None = Field(None, max_length=1000)


class MergeOut(BaseModel):
    id: uuid.UUID
    master_id: uuid.UUID
    master_code: str
    merged_id: uuid.UUID
    merged_code: str
    merged_name: str
    merged_by_name: str | None
    merged_at: datetime
    unmerged_at: datetime | None
    unmerged_by_name: str | None
    conflicts: list[dict[str, Any]]
    note: str | None


class CandidateDuplicatesOut(BaseModel):
    open_cases: list[CaseOut]
    merges: list[MergeOut]


def _people(db: DbDep, ids: set[uuid.UUID]) -> dict[uuid.UUID, PersonOut]:
    return {c.id: PersonOut(id=c.id, code=c.code, full_name=c.full_name, current_title=c.current_title,
                            current_employer=c.current_employer, current_location=c.current_location,
                            status=c.status)
            for c in db.scalars(select(Candidate).where(Candidate.id.in_(ids)))}


def _cases_out(db: DbDep, cases: list[DuplicateReviewCase]) -> list[CaseOut]:
    people = _people(db, {c.candidate_a_id for c in cases} | {c.candidate_b_id for c in cases})
    names = user_names(db, {c.reviewed_by for c in cases if c.reviewed_by})
    return [CaseOut(id=c.id, classification=c.classification, confidence=c.confidence, status=c.status,
                    reasons=[ReasonOut(**r) for r in c.reasons], review_note=c.review_note,
                    reviewed_by_name=names.get(c.reviewed_by) if c.reviewed_by else None, reviewed_at=c.reviewed_at,
                    created_at=c.created_at, a=people[c.candidate_a_id], b=people[c.candidate_b_id]) for c in cases]


def _merges_out(db: DbDep, rows: list[CandidateMergeHistory]) -> list[MergeOut]:
    people = _people(db, {r.master_id for r in rows} | {r.merged_id for r in rows})
    names = user_names(db, {x for r in rows for x in (r.merged_by, r.unmerged_by) if x})
    return [MergeOut(id=r.id, master_id=r.master_id, master_code=people[r.master_id].code, merged_id=r.merged_id,
                     merged_code=people[r.merged_id].code, merged_name=people[r.merged_id].full_name,
                     merged_by_name=names.get(r.merged_by) if r.merged_by else None, merged_at=r.merged_at,
                     unmerged_at=r.unmerged_at, unmerged_by_name=names.get(r.unmerged_by) if r.unmerged_by else None,
                     conflicts=r.conflicts, note=r.note) for r in rows]


def _get_case(db: DbDep, case_id: uuid.UUID) -> DuplicateReviewCase:
    case = db.get(DuplicateReviewCase, case_id)
    if case is None:
        raise NotFound("Duplicate case not found.")
    return case


def _stats(db: DbDep, candidate_id: uuid.UUID) -> ProfileStats:
    def count(model: Any) -> int:
        return int(db.scalar(select(func.count()).select_from(model).where(model.candidate_id == candidate_id)) or 0)
    return ProfileStats(applications=count(CandidateApplication), resumes=count(CandidateResume),
                        notes=count(CandidateNote))


@router.get("/duplicates")
def list_cases(_: CanReview, db: DbDep,
               status: Literal["open", "kept_separate", "merged", "all"] = "open",
               classification: Literal["exact", "high", "medium", "low"] | None = None,
               limit: Annotated[int, Query(ge=1, le=100)] = 25,
               offset: Annotated[int, Query(ge=0)] = 0) -> CasePageOut:
    stmt = select(DuplicateReviewCase)
    if status == "open":
        stmt = stmt.where(DuplicateReviewCase.status.in_(OPEN_STATUSES))
    elif status != "all":
        stmt = stmt.where(DuplicateReviewCase.status == status)
    if classification:
        stmt = stmt.where(DuplicateReviewCase.classification == classification)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list(db.scalars(stmt.order_by(DuplicateReviewCase.confidence.desc(), DuplicateReviewCase.created_at.desc())
                           .limit(limit).offset(offset)))
    return CasePageOut(items=_cases_out(db, rows), total=total)


@router.get("/duplicates/counts")
def counts(_: CanReview, db: DbDep) -> CountsOut:
    rows = dict(db.execute(select(DuplicateReviewCase.classification, func.count())
                           .where(DuplicateReviewCase.status.in_(OPEN_STATUSES))
                           .group_by(DuplicateReviewCase.classification)).tuples().all())
    return CountsOut(exact=rows.get("exact", 0), high=rows.get("high", 0), medium=rows.get("medium", 0),
                     low=rows.get("low", 0), open=sum(rows.values()))


@router.get("/duplicates/{case_id}")
def get_case(case_id: uuid.UUID, principal: CanReview, db: DbDep) -> CaseDetailOut:
    case = _get_case(db, case_id)
    a, b = db.get(Candidate, case.candidate_a_id), db.get(Candidate, case.candidate_b_id)
    if a is None or b is None:
        raise NotFound("Candidate not found.")
    return CaseDetailOut(case=_cases_out(db, [case])[0], a=candidate_out(db, principal, a),
                         b=candidate_out(db, principal, b), a_stats=_stats(db, a.id), b_stats=_stats(db, b.id),
                         mergeable_fields=list(FIELDS))


@router.post("/duplicates/{case_id}/decision")
def decide(case_id: uuid.UUID, body: DecisionIn, actor: CanReview, db: DbDep) -> CaseOut:
    case = _get_case(db, case_id)
    if case.status in ("merged", "superseded"):
        raise Conflict("This case is already resolved by a merge.")
    case.status = DECISION_STATUS[body.decision]
    case.review_note, case.reviewed_by, case.reviewed_at = body.note, actor.user_id, utcnow()
    audit.record(db, "duplicate.decided", actor_id=actor.user_id, entity_type="duplicate_case", entity_id=case.id,
                 after={"decision": body.decision}, ip=actor.ip)
    db.commit()
    return _cases_out(db, [case])[0]


@router.post("/duplicates/{case_id}/merge")
def merge_case(case_id: uuid.UUID, body: MergeIn, actor: CanMerge, db: DbDep) -> MergeOut:
    case = _get_case(db, case_id)
    if case.status not in OPEN_STATUSES:
        raise Conflict("Only open cases can be merged. Reopen the case first.")
    pair = {case.candidate_a_id, case.candidate_b_id}
    if body.master_id not in pair:
        raise Unprocessable("The master must be one of the two candidates in this case.")
    merged_id = (pair - {body.master_id}).pop()
    history = merging.merge(db, actor, master_id=body.master_id, merged_id=merged_id,
                            field_choices=dict(body.field_choices), case_id=case.id, note=body.note)
    return _merges_out(db, [history])[0]


@router.post("/merges/{merge_id}/unmerge")
def unmerge(merge_id: uuid.UUID, actor: CanMerge, db: DbDep) -> MergeOut:
    return _merges_out(db, [merging.unmerge(db, actor, merge_id)])[0]


@router.get("/candidates/{candidate_id}/duplicates")
def candidate_duplicates(candidate_id: uuid.UUID, principal: CanView, db: DbDep) -> CandidateDuplicatesOut:
    cases = service.open_cases_for(db, candidate_id) if principal.can("duplicate.review") else []
    return CandidateDuplicatesOut(open_cases=_cases_out(db, cases),
                                  merges=_merges_out(db, merging.history_for(db, candidate_id)))


@router.post("/candidates/{candidate_id}/scan-duplicates")
def scan(candidate_id: uuid.UUID, _: CanReview, db: DbDep) -> list[CaseOut]:
    if db.get(Candidate, candidate_id) is None:
        raise NotFound("Candidate not found.")
    service.scan_candidate(db, candidate_id)
    return _cases_out(db, service.open_cases_for(db, candidate_id))
