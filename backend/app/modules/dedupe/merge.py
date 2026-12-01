"""Merge two candidate profiles, and reverse a merge (docs/01 section 8, ADR-009).

Rules:
  * Only a person with duplicate.merge does this, always from a review case or an explicit choice.
  * Nothing is deleted. The merged profile is retired (status 'merged', merged_into_id = master)
    and keeps its id, so old links and external references still resolve.
  * Every row that moves is recorded by id, so an unmerge moves back exactly those rows.
  * If both profiles are in the same requirement's pipeline, the merged profile's application
    stays where it is (the database allows one application per candidate and requirement); it
    is reported as a conflict and still shown on the master's profile.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select, true, update
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import utcnow
from app.core.errors import Conflict, NotFound, Unprocessable
from app.modules.dedupe.models import OPEN_STATUSES, CandidateMergeHistory, DuplicateReviewCase
from app.modules.identity.principal import Principal
from app.modules.pipeline.models import CandidateApplication
from app.modules.talent.models import (
    Candidate,
    CandidateConsent,
    CandidateEducation,
    CandidateEmployment,
    CandidateIdentifier,
    CandidateNote,
    CandidateResume,
    CandidateSkill,
    CandidateSource,
    ContactReveal,
)
from app.modules.talent.service import FIELDS, _sync_primary_identifiers, refresh_search_doc

# Rows that simply change owner. (Skills, employment and education are combined separately.)
MOVABLE: dict[str, Any] = {
    "candidate_identifiers": CandidateIdentifier,
    "candidate_sources": CandidateSource,
    "candidate_consents": CandidateConsent,
    "candidate_notes": CandidateNote,
    "candidate_contact_reveals": ContactReveal,
}


def _json(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, list):
        return [_json(v) for v in value]
    return value


def snapshot(c: Candidate) -> dict[str, Any]:
    return {
        "fields": {k: _json(getattr(c, k)) for k in FIELDS},
        "version": c.version,
        "skills": [{"skill_id": str(s.skill_id), "years": _json(s.years), "evidence": s.evidence} for s in c.skills],
        "employments": [{"employer": e.employer, "title": e.title, "start_date": _json(e.start_date),
                         "end_date": _json(e.end_date), "summary": e.summary} for e in c.employments],
        "educations": [{"degree": e.degree, "specialisation": e.specialisation, "institute": e.institute,
                        "grad_year": e.grad_year} for e in c.educations],
    }


def _decimal(value: str | None) -> Decimal | None:
    return Decimal(value) if value is not None else None


def _restore_field(name: str, value: Any) -> Any:
    """Inverse of _json for the profile fields."""
    if value is None:
        return None
    if name.endswith("_id"):
        return uuid.UUID(value)
    if name in ("total_exp_years", "relevant_exp_years", "current_ctc", "expected_ctc"):
        return Decimal(value)
    return value


def _lock(db: DbSession, candidate_id: uuid.UUID) -> Candidate:
    c = db.scalar(select(Candidate).where(Candidate.id == candidate_id).with_for_update())
    if c is None:
        raise NotFound("Candidate not found.")
    return c


def _move(db: DbSession, model: Any, from_id: uuid.UUID, to_id: uuid.UUID) -> list[str]:
    ids = db.scalars(update(model).where(model.candidate_id == from_id).values(candidate_id=to_id)
                     .returning(model.id))
    return [str(i) for i in ids]


def merge(db: DbSession, actor: Principal, *, master_id: uuid.UUID, merged_id: uuid.UUID,
          field_choices: dict[str, str], case_id: uuid.UUID | None, note: str | None) -> CandidateMergeHistory:
    """``field_choices`` maps a profile field to "master" or "merged" (default "master")."""
    if master_id == merged_id:
        raise Unprocessable("Choose two different candidates.")
    unknown = set(field_choices) - set(FIELDS)
    if unknown or any(v not in ("master", "merged") for v in field_choices.values()):
        raise Unprocessable("Invalid field choices.")
    # Lock in a fixed order so two simultaneous merges cannot deadlock.
    first, second = sorted([master_id, merged_id])
    locked = {first: _lock(db, first), second: _lock(db, second)}
    master, merged = locked[master_id], locked[merged_id]
    if master.status != "active" or merged.status != "active":
        raise Conflict("Both candidates must be active. One of them was already merged.")

    history = CandidateMergeHistory(master_id=master.id, merged_id=merged.id, case_id=case_id,
                                    master_snapshot=snapshot(master), merged_snapshot=snapshot(merged),
                                    field_choices=field_choices, moved={}, conflicts=[], note=note,
                                    master_version_after=0, merged_by=actor.user_id)
    moved: dict[str, Any] = {}

    # 1. Field values chosen from the merged profile.
    for name, choice in field_choices.items():
        if choice == "merged":
            setattr(master, name, getattr(merged, name))

    # 2. Rows that change owner.
    for table, model in MOVABLE.items():
        moved[table] = _move(db, model, merged.id, master.id)

    # 3. Resumes: all versions move; the master's current resume stays current.
    master_has_current = db.scalar(select(CandidateResume.id).where(
        CandidateResume.candidate_id == master.id, CandidateResume.is_current.is_(True))) is not None
    merged_current = db.scalar(select(CandidateResume.id).where(
        CandidateResume.candidate_id == merged.id, CandidateResume.is_current.is_(True)))
    if master_has_current and merged_current:
        db.execute(update(CandidateResume).where(CandidateResume.id == merged_current).values(is_current=False))
    moved["candidate_resumes"] = _move(db, CandidateResume, merged.id, master.id)
    moved["merged_current_resume"] = str(merged_current) if merged_current else None

    # 4. Applications, except where the master is already in the same requirement.
    taken = set(db.scalars(select(CandidateApplication.requirement_id).where(
        CandidateApplication.candidate_id == master.id)))
    conflicts = list(db.execute(select(CandidateApplication.id, CandidateApplication.requirement_id).where(
        CandidateApplication.candidate_id == merged.id, CandidateApplication.requirement_id.in_(taken))).tuples())
    conflict_ids = [a for a, _ in conflicts]
    moved["candidate_applications"] = [str(i) for i in db.scalars(
        update(CandidateApplication)
        .where(CandidateApplication.candidate_id == merged.id, CandidateApplication.id.notin_(conflict_ids))
        .values(candidate_id=master.id).returning(CandidateApplication.id))]
    history.conflicts = [{"application_id": str(a), "requirement_id": str(r),
                          "kept_with": "merged profile (both were in this requirement's pipeline)"}
                         for a, r in conflicts]

    # 5. Skills: union; where both have a skill, keep the higher number of years.
    master_skills = {s.skill_id: s for s in master.skills}
    added_skills = []
    for s in merged.skills:
        if s.skill_id not in master_skills:
            master.skills.append(CandidateSkill(skill_id=s.skill_id, years=s.years, evidence=s.evidence))
            added_skills.append(str(s.skill_id))
        elif s.years is not None and (master_skills[s.skill_id].years or 0) < s.years:
            master_skills[s.skill_id].years = s.years
    moved["skills_added"] = added_skills
    merged.skills = []

    # 6. Employment and education: move the entries the master does not already have.
    def emp_key(e: CandidateEmployment) -> tuple[Any, ...]:
        return (e.employer.strip().lower(), (e.title or "").strip().lower(), e.start_date)

    def edu_key(e: CandidateEducation) -> tuple[Any, ...]:
        return (e.degree.strip().lower(), (e.institute or "").strip().lower(), e.grad_year)

    # Bulk updates by id (changing the owner on objects still in the merged profile's collection
    # would be undone by the ORM when it saves that collection).
    have_emp = {emp_key(e) for e in master.employments}
    emp_ids = [e.id for e in merged.employments if emp_key(e) not in have_emp]
    have_edu = {edu_key(e) for e in master.educations}
    edu_ids = [e.id for e in merged.educations if edu_key(e) not in have_edu]
    db.flush()
    if emp_ids:
        db.execute(update(CandidateEmployment).where(CandidateEmployment.id.in_(emp_ids))
                   .values(candidate_id=master.id, sort_order=CandidateEmployment.sort_order + 1000))
    if edu_ids:
        db.execute(update(CandidateEducation).where(CandidateEducation.id.in_(edu_ids))
                   .values(candidate_id=master.id, sort_order=CandidateEducation.sort_order + 1000))
    moved["candidate_employments"] = [str(i) for i in emp_ids]
    moved["candidate_educations"] = [str(i) for i in edu_ids]
    # Entries the master already had are removed from the retired profile; its snapshot keeps them.
    db.execute(delete(CandidateEmployment).where(CandidateEmployment.candidate_id == merged.id))
    db.execute(delete(CandidateEducation).where(CandidateEducation.candidate_id == merged.id))
    db.expire(master, ["employments", "educations"])
    db.expire(merged, ["employments", "educations"])

    # 7. Other open cases involving the retired profile are superseded (reopened on unmerge).
    moved["superseded_cases"] = [str(i) for i in db.scalars(
        update(DuplicateReviewCase)
        .where((DuplicateReviewCase.candidate_a_id == merged.id) | (DuplicateReviewCase.candidate_b_id == merged.id),
               DuplicateReviewCase.status.in_(OPEN_STATUSES),
               DuplicateReviewCase.id != case_id if case_id else true())
        .values(status="superseded").returning(DuplicateReviewCase.id))]

    # 8. Retire the merged profile and finish.
    now = utcnow()
    merged.status, merged.merged_into_id, merged.version = "merged", master.id, merged.version + 1
    master.version += 1
    verified = [d for d in (master.last_verified_at, merged.last_verified_at) if d]
    master.last_verified_at = max(verified) if verified else None  # the more recent confirmation counts
    _sync_primary_identifiers(db, master)
    refresh_search_doc(db, master.id)
    history.moved = moved
    history.master_version_after = master.version
    db.add(history)
    if case_id:
        case = db.get(DuplicateReviewCase, case_id)
        if case is not None:
            case.status, case.reviewed_by, case.reviewed_at = "merged", actor.user_id, now
            case.review_note = note
    db.flush()
    audit.record(db, "candidate.merged", actor_id=actor.user_id, entity_type="candidate", entity_id=master.id,
                 after={"merged_id": str(merged.id), "merge_id": str(history.id),
                        "conflicts": len(history.conflicts)}, ip=actor.ip)
    db.commit()
    return history


def unmerge(db: DbSession, actor: Principal, merge_id: uuid.UUID) -> CandidateMergeHistory:
    history = db.scalar(select(CandidateMergeHistory).where(CandidateMergeHistory.id == merge_id).with_for_update())
    if history is None:
        raise NotFound("Merge record not found.")
    if history.unmerged_at is not None:
        raise Conflict("This merge has already been reversed.")
    first, second = sorted([history.master_id, history.merged_id])
    locked = {first: _lock(db, first), second: _lock(db, second)}
    master, merged = locked[history.master_id], locked[history.merged_id]
    if merged.status != "merged" or merged.merged_into_id != master.id or master.status != "active":
        raise Conflict("The profiles have changed since this merge (for example, merged again), so it cannot be "
                       "reversed automatically.")
    moved = history.moved

    def back(model: Any, ids: list[str]) -> None:
        if ids:
            db.execute(update(model).where(model.id.in_([uuid.UUID(i) for i in ids])).values(candidate_id=merged.id))

    for table, model in MOVABLE.items():
        back(model, moved.get(table, []))
    back(CandidateResume, moved.get("candidate_resumes", []))
    back(CandidateApplication, moved.get("candidate_applications", []))
    if moved.get("merged_current_resume"):
        db.execute(update(CandidateResume).where(CandidateResume.id == uuid.UUID(moved["merged_current_resume"]))
                   .values(is_current=True))

    # Employment/education/skills of the retired profile come back from its snapshot.
    for ids, model in ((moved.get("candidate_employments", []), CandidateEmployment),
                       (moved.get("candidate_educations", []), CandidateEducation)):
        if ids:
            db.execute(delete(model).where(model.id.in_([uuid.UUID(i) for i in ids])))
    snap = history.merged_snapshot
    db.expire(master, ["employments", "educations"])
    db.expire(merged, ["skills", "employments", "educations"])
    merged.skills = [CandidateSkill(skill_id=uuid.UUID(s["skill_id"]), years=_decimal(s["years"]),
                                    evidence=s["evidence"]) for s in snap["skills"]]
    merged.employments = [CandidateEmployment(
        employer=e["employer"], title=e["title"], summary=e["summary"], sort_order=i,
        start_date=date.fromisoformat(e["start_date"]) if e["start_date"] else None,
        end_date=date.fromisoformat(e["end_date"]) if e["end_date"] else None)
        for i, e in enumerate(snap["employments"])]
    merged.educations = [CandidateEducation(sort_order=i, **e) for i, e in enumerate(snap["educations"])]

    # The master's own fields and skills: restored only if nobody edited the master since the merge.
    master_restored = master.version == history.master_version_after
    if master_restored:
        for name, value in history.master_snapshot["fields"].items():
            setattr(master, name, _restore_field(name, value))
        added = {uuid.UUID(s) for s in moved.get("skills_added", [])}
        original_years = {uuid.UUID(s["skill_id"]): s["years"] for s in history.master_snapshot["skills"]}
        master.skills = [s for s in master.skills if s.skill_id not in added]
        for s in master.skills:
            if s.skill_id in original_years:
                s.years = _decimal(original_years[s.skill_id])

    # Cases.
    superseded = [uuid.UUID(i) for i in moved.get("superseded_cases", [])]
    if superseded:
        db.execute(update(DuplicateReviewCase).where(DuplicateReviewCase.id.in_(superseded)).values(status="open"))
    if history.case_id:
        db.execute(update(DuplicateReviewCase).where(DuplicateReviewCase.id == history.case_id)
                   .values(status="kept_separate", reviewed_by=actor.user_id, reviewed_at=utcnow(),
                           review_note="Merge reversed"))

    merged.status, merged.merged_into_id = "active", None
    merged.version += 1
    master.version += 1
    history.unmerged_at, history.unmerged_by = utcnow(), actor.user_id
    db.flush()
    _sync_primary_identifiers(db, master)
    _sync_primary_identifiers(db, merged)
    refresh_search_doc(db, master.id)
    refresh_search_doc(db, merged.id)
    audit.record(db, "candidate.unmerged", actor_id=actor.user_id, entity_type="candidate", entity_id=master.id,
                 after={"merged_id": str(merged.id), "merge_id": str(history.id),
                        "master_fields_restored": master_restored}, ip=actor.ip)
    db.commit()
    return history


def history_for(db: DbSession, candidate_id: uuid.UUID) -> list[CandidateMergeHistory]:
    return list(db.scalars(select(CandidateMergeHistory).where(
        (CandidateMergeHistory.master_id == candidate_id) | (CandidateMergeHistory.merged_id == candidate_id))
        .order_by(CandidateMergeHistory.merged_at.desc())))
