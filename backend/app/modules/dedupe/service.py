"""Find possible duplicates for a candidate and record review cases."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable
from decimal import Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session as DbSession

from app.core.clock import utcnow
from app.modules.dedupe.compare import Profile, normalise_employer, normalise_institute, resume_shingles, score
from app.modules.dedupe.models import OPEN_STATUSES, DuplicateReviewCase
from app.modules.talent.models import (
    Candidate,
    CandidateEducation,
    CandidateEmployment,
    CandidateIdentifier,
    CandidateResume,
    CandidateSkill,
)

log = logging.getLogger(__name__)

NAME_SIMILARITY_FLOOR = 0.45  # pg_trgm similarity used only to choose who to compare
MAX_COMPARISONS = 50


def load_profiles(db: DbSession, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Profile]:
    ids = list(set(ids))
    if not ids:
        return {}
    rows = {c.id: c for c in db.scalars(select(Candidate).where(Candidate.id.in_(ids)))}
    idents: dict[uuid.UUID, dict[str, set[str]]] = {i: {"email": set(), "phone": set(), "linkedin": set()} for i in ids}
    for cid, kind, value in db.execute(select(CandidateIdentifier.candidate_id, CandidateIdentifier.kind,
                                              CandidateIdentifier.value).where(CandidateIdentifier.candidate_id.in_(ids))):
        idents[cid][kind].add(value)
    employers: dict[uuid.UUID, set[str]] = {i: set() for i in ids}
    for cid, employer in db.execute(select(CandidateEmployment.candidate_id, CandidateEmployment.employer)
                                    .where(CandidateEmployment.candidate_id.in_(ids))):
        employers[cid].add(normalise_employer(employer))
    for c in rows.values():
        if c.current_employer:
            employers[c.id].add(normalise_employer(c.current_employer))
    education: dict[uuid.UUID, set[tuple[str, int]]] = {i: set() for i in ids}
    for cid, inst, year in db.execute(select(CandidateEducation.candidate_id, CandidateEducation.institute,
                                             CandidateEducation.grad_year)
                                      .where(CandidateEducation.candidate_id.in_(ids))):
        if inst and year:
            education[cid].add((normalise_institute(inst), year))
    skills: dict[uuid.UUID, set[str]] = {i: set() for i in ids}
    for cid, sid in db.execute(select(CandidateSkill.candidate_id, CandidateSkill.skill_id)
                               .where(CandidateSkill.candidate_id.in_(ids))):
        skills[cid].add(str(sid))
    texts = dict(db.execute(select(CandidateResume.candidate_id, CandidateResume.extracted_text)
                            .where(CandidateResume.candidate_id.in_(ids), CandidateResume.is_current.is_(True)))
                 .tuples().all())
    return {
        cid: Profile(id=str(cid), name=c.full_name, emails=frozenset(idents[cid]["email"]),
                     phones=frozenset(idents[cid]["phone"]), linkedins=frozenset(idents[cid]["linkedin"]),
                     employers=frozenset(employers[cid]), education=frozenset(education[cid]),
                     skills=frozenset(skills[cid]), shingles=resume_shingles(texts.get(cid)))
        for cid, c in rows.items()
    }


def comparison_set(db: DbSession, candidate: Candidate) -> set[uuid.UUID]:
    """Who is worth comparing with: shared identifiers, or a similar name (trigram index)."""
    values = list(db.execute(select(CandidateIdentifier.kind, CandidateIdentifier.value)
                             .where(CandidateIdentifier.candidate_id == candidate.id)).tuples())
    found: set[uuid.UUID] = set()
    if values:
        found |= set(db.scalars(
            select(CandidateIdentifier.candidate_id).join(Candidate, Candidate.id == CandidateIdentifier.candidate_id)
            .where(or_(*[and_(CandidateIdentifier.kind == k, CandidateIdentifier.value == v) for k, v in values]),
                   Candidate.status == "active", Candidate.id != candidate.id)))
    similarity = func.similarity(Candidate.full_name, candidate.full_name)
    found |= set(db.scalars(
        select(Candidate.id).where(Candidate.status == "active", Candidate.id != candidate.id,
                                   similarity > NAME_SIMILARITY_FLOOR)
        .order_by(similarity.desc()).limit(MAX_COMPARISONS)))
    return found


def _existing_pairs(db: DbSession, candidate_id: uuid.UUID) -> set[uuid.UUID]:
    rows = db.execute(select(DuplicateReviewCase.candidate_a_id, DuplicateReviewCase.candidate_b_id)
                      .where(or_(DuplicateReviewCase.candidate_a_id == candidate_id,
                                 DuplicateReviewCase.candidate_b_id == candidate_id)))
    return {b if a == candidate_id else a for a, b in rows}


def scan_candidate(db: DbSession, candidate_id: uuid.UUID) -> list[DuplicateReviewCase]:
    """Compare one candidate with likely matches; create a case for each new possible duplicate
    pair. Commits. Idempotent: pairs that already have a case (any status) are left alone."""
    candidate = db.get(Candidate, candidate_id)
    if candidate is None or candidate.status != "active":
        return []
    others = comparison_set(db, candidate) - _existing_pairs(db, candidate.id)
    if not others:
        return []
    profiles = load_profiles(db, [candidate.id, *others])
    me = profiles[candidate.id]
    created: list[DuplicateReviewCase] = []
    for other_id in others:
        match = score(profiles[other_id], me)
        if match is None:
            continue
        other = db.get(Candidate, other_id)
        other_is_older = other is not None and other.created_at <= candidate.created_at
        older, newer = (other_id, candidate.id) if other_is_older else (candidate.id, other_id)
        case = DuplicateReviewCase(
            candidate_a_id=older, candidate_b_id=newer, classification=match.classification,
            confidence=Decimal(match.confidence),
            reasons=[{"signal": r.signal, "detail": r.detail, "points": r.points} for r in match.reasons])
        db.add(case)
        created.append(case)
    db.commit()
    return created


def scan_safely(db: DbSession, candidate_id: uuid.UUID) -> None:
    """Run after a candidate change has been committed. A scanning problem must never undo or
    block the recruiter's save, so it is logged instead (the nightly scan retries)."""
    try:
        scan_candidate(db, candidate_id)
    except Exception:
        db.rollback()
        log.exception("duplicate scan failed for a candidate; the nightly scan will retry")


def open_cases_for(db: DbSession, candidate_id: uuid.UUID) -> list[DuplicateReviewCase]:
    return list(db.scalars(select(DuplicateReviewCase).where(
        or_(DuplicateReviewCase.candidate_a_id == candidate_id, DuplicateReviewCase.candidate_b_id == candidate_id),
        DuplicateReviewCase.status.in_(OPEN_STATUSES)).order_by(DuplicateReviewCase.confidence.desc())))


def rescan_recent(db: DbSession, hours: int = 48) -> int:
    since = utcnow().timestamp() - hours * 3600
    ids = list(db.scalars(select(Candidate.id).where(
        Candidate.status == "active", func.extract("epoch", Candidate.updated_at) >= since)))
    for cid in ids:
        scan_safely(db, cid)
    return len(ids)
