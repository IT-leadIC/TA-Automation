"""Candidate talent-pool use cases."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, exists, func, literal_column, or_, select, text, update
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import utcnow
from app.core.errors import AppError, NotFound, Unprocessable, check_version
from app.modules.dedupe import service as dedupe
from app.modules.files import service as files
from app.modules.files.extract import extract_text
from app.modules.files.models import StoredFile
from app.modules.files.scanner import Scanner
from app.modules.files.storage import Storage
from app.modules.identity.principal import Principal
from app.modules.talent import normalise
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
from app.modules.taxonomy.models import Skill, VlsiDomain

FIELDS = (
    "full_name", "primary_email", "primary_phone", "linkedin_url", "current_location", "preferred_locations",
    "total_exp_years", "relevant_exp_years", "current_employer", "current_title", "domain_id", "subdomain_id",
    "current_ctc", "expected_ctc", "notice_days", "availability", "summary", "owner_recruiter_id",
    "do_not_contact",
)
CONTACT_FIELDS = ("primary_email", "primary_phone", "linkedin_url")
PRIVATE_FIELDS = (*CONTACT_FIELDS, "current_ctc", "expected_ctc")


class DuplicateCandidate(AppError):
    status_code, code, title = 409, "duplicate_candidate", "This candidate is already in the database"


@dataclass(frozen=True, slots=True)
class DuplicateMatch:
    candidate_id: uuid.UUID
    code: str
    full_name: str
    kind: str  # email | phone | linkedin


# --- identifiers and duplicates ----------------------------------------------------------
def normalised_identifiers(email: str | None, phone: str | None, linkedin: str | None) -> list[tuple[str, str]]:
    pairs = [("email", normalise.email(email)), ("phone", normalise.phone(phone)),
             ("linkedin", normalise.linkedin(linkedin))]
    return [(kind, value) for kind, value in pairs if value]


def find_duplicates(db: DbSession, identifiers: list[tuple[str, str]],
                    exclude: uuid.UUID | None = None) -> list[DuplicateMatch]:
    if not identifiers:
        return []
    conds = [and_(CandidateIdentifier.kind == k, CandidateIdentifier.value == v) for k, v in identifiers]
    stmt = (select(Candidate.id, Candidate.code, Candidate.full_name, CandidateIdentifier.kind)
            .join(CandidateIdentifier, CandidateIdentifier.candidate_id == Candidate.id)
            .where(or_(*conds), Candidate.status == "active"))
    if exclude is not None:
        stmt = stmt.where(Candidate.id != exclude)
    seen: dict[tuple[uuid.UUID, str], DuplicateMatch] = {}
    for cid, code, name, kind in db.execute(stmt):
        seen.setdefault((cid, kind), DuplicateMatch(cid, code, name, kind))
    return list(seen.values())


def _guard_duplicates(db: DbSession, identifiers: list[tuple[str, str]], *, exclude: uuid.UUID | None,
                      allow_phone_match: bool) -> None:
    """Email or LinkedIn match = same person (ADR-009): refuse. Phone match: refuse unless the
    user confirms it is a different person (shared or recycled numbers exist)."""
    matches = find_duplicates(db, identifiers, exclude)
    blocking = [m for m in matches if m.kind != "phone" or not allow_phone_match]
    if blocking:
        kinds = sorted({m.kind for m in blocking})
        raise DuplicateCandidate(
            f"A candidate with the same {' and '.join(kinds)} already exists.",
            extra={"matches": [{"candidate_id": str(m.candidate_id), "code": m.code, "full_name": m.full_name,
                                "kind": m.kind} for m in blocking],
                   "phone_only": all(m.kind == "phone" for m in blocking)},
        )


def _sync_primary_identifiers(db: DbSession, c: Candidate) -> None:
    """Keep one primary identifier per kind matching the profile fields (older ones are kept,
    not deleted, so past addresses still match imports)."""
    current = normalised_identifiers(c.primary_email, c.primary_phone, c.linkedin_url)
    db.execute(update(CandidateIdentifier).where(CandidateIdentifier.candidate_id == c.id)
               .values(is_primary=False))
    for kind, value in current:
        row = db.scalar(select(CandidateIdentifier).where(CandidateIdentifier.candidate_id == c.id,
                                                          CandidateIdentifier.kind == kind,
                                                          CandidateIdentifier.value == value))
        if row is None:
            db.add(CandidateIdentifier(candidate_id=c.id, kind=kind, value=value, is_primary=True))
        else:
            row.is_primary = True


# --- search document -----------------------------------------------------------------------
_SEARCH_SQL = text("""
UPDATE candidates c SET search_doc =
    setweight(to_tsvector('simple', coalesce(c.full_name, '') || ' ' || coalesce(c.current_title, '')), 'A')
 || setweight(to_tsvector('simple', coalesce(c.current_employer, '') || ' ' || coalesce(c.current_location, '')
        || ' ' || coalesce((SELECT string_agg(s.name, ' ') FROM candidate_skills cs JOIN skills s ON s.id = cs.skill_id
                            WHERE cs.candidate_id = c.id), '')
        || ' ' || coalesce((SELECT string_agg(a.alias, ' ') FROM candidate_skills cs
                            JOIN skill_aliases a ON a.skill_id = cs.skill_id WHERE cs.candidate_id = c.id), '')), 'B')
 || setweight(to_tsvector('simple', coalesce(c.summary, '') || ' '
        || coalesce((SELECT string_agg(e.employer || ' ' || coalesce(e.title, ''), ' ')
                     FROM candidate_employments e WHERE e.candidate_id = c.id), '')), 'C')
 || setweight(to_tsvector('simple', left(coalesce((SELECT r.extracted_text FROM candidate_resumes r
                     WHERE r.candidate_id = c.id AND r.is_current), ''), 200000)), 'D')
WHERE c.id = :cid
""")


def refresh_search_doc(db: DbSession, candidate_id: uuid.UUID) -> None:
    db.flush()
    db.execute(_SEARCH_SQL, {"cid": candidate_id})


# --- create / update ---------------------------------------------------------------------
def _validate(db: DbSession, v: dict[str, Any]) -> None:
    if v.get("domain_id"):
        d = db.get(VlsiDomain, v["domain_id"])
        if d is None or d.parent_id is not None:
            raise Unprocessable("Choose a top-level VLSI domain.")
    if v.get("subdomain_id"):
        s = db.get(VlsiDomain, v["subdomain_id"])
        if s is None or s.parent_id != v.get("domain_id"):
            raise Unprocessable("The subdomain does not belong to the chosen domain.")
    rel, tot = v.get("relevant_exp_years"), v.get("total_exp_years")
    if rel is not None and tot is not None and Decimal(rel) > Decimal(tot):
        raise Unprocessable("Relevant experience cannot be more than total experience.")


def _clean_contacts(v: dict[str, Any]) -> None:
    """Store contact fields in normalised form where possible (as typed otherwise)."""
    if v.get("primary_email"):
        v["primary_email"] = normalise.email(v["primary_email"]) or v["primary_email"].strip()
    if v.get("primary_phone"):
        v["primary_phone"] = normalise.phone(v["primary_phone"]) or v["primary_phone"].strip()
    if v.get("linkedin_url"):
        canon = normalise.linkedin(v["linkedin_url"])
        v["linkedin_url"] = f"https://www.{canon}" if canon else v["linkedin_url"].strip()


def _set_lists(db: DbSession, c: Candidate, skills: Sequence[dict[str, Any]] | None,
               employments: Sequence[dict[str, Any]] | None, educations: Sequence[dict[str, Any]] | None) -> list[str]:
    changed = []
    if skills is not None:
        ids = [s["skill_id"] for s in skills]
        if len(set(db.scalars(select(Skill.id).where(Skill.id.in_(ids))))) != len(set(ids)):
            raise NotFound("Some skills were not found.")
        c.skills = [CandidateSkill(skill_id=s["skill_id"], years=s.get("years"),
                                   evidence=s.get("evidence", "recruiter")) for s in skills]
        changed.append("skills")
    if employments is not None:
        c.employments = [CandidateEmployment(sort_order=i, **e) for i, e in enumerate(employments)]
        changed.append("employments")
    if educations is not None:
        c.educations = [CandidateEducation(sort_order=i, **e) for i, e in enumerate(educations)]
        changed.append("educations")
    return changed


@dataclass
class NewCandidate:
    values: dict[str, Any]
    skills: list[dict[str, Any]] = field(default_factory=list)
    employments: list[dict[str, Any]] = field(default_factory=list)
    educations: list[dict[str, Any]] = field(default_factory=list)
    source: dict[str, Any] | None = None
    allow_phone_match: bool = False


def create_candidate(db: DbSession, actor: Principal, new: NewCandidate) -> Candidate:
    v = dict(new.values)
    _clean_contacts(v)
    _validate(db, v)
    _guard_duplicates(db, normalised_identifiers(v.get("primary_email"), v.get("primary_phone"),
                                                 v.get("linkedin_url")),
                      exclude=None, allow_phone_match=new.allow_phone_match)
    number = db.scalar(text("SELECT nextval('candidate_code_seq')"))
    c = Candidate(code=f"CAN-{number:06d}", created_by=actor.user_id,
                  owner_recruiter_id=v.pop("owner_recruiter_id", None) or actor.user_id,
                  **{k: val for k, val in v.items() if k in FIELDS})
    db.add(c)
    db.flush()
    _set_lists(db, c, new.skills, new.employments, new.educations)
    _sync_primary_identifiers(db, c)
    if new.source:
        db.add(CandidateSource(candidate_id=c.id, sourced_by=actor.user_id, **new.source))
    refresh_search_doc(db, c.id)
    audit.record(db, "candidate.created", actor_id=actor.user_id, entity_type="candidate", entity_id=c.id,
                 after={"ref": c.code, "source": (new.source or {}).get("source")}, ip=actor.ip)
    db.commit()
    dedupe.scan_safely(db, c.id)
    return c


def get_candidate(db: DbSession, candidate_id: uuid.UUID) -> Candidate:
    c = db.get(Candidate, candidate_id)
    if c is None or c.status == "anonymised":
        raise NotFound("Candidate not found.")
    return c


def update_candidate(db: DbSession, actor: Principal, candidate_id: uuid.UUID, version: int,
                     changes: dict[str, Any], *, skills: list[dict[str, Any]] | None = None,
                     employments: list[dict[str, Any]] | None = None,
                     educations: list[dict[str, Any]] | None = None, allow_phone_match: bool = False) -> Candidate:
    c = db.scalar(select(Candidate).where(Candidate.id == candidate_id).with_for_update())
    if c is None or c.status != "active":
        raise NotFound("Candidate not found.")
    check_version(c.version, version)
    _clean_contacts(changes)
    merged = {k: changes.get(k, getattr(c, k)) for k in FIELDS}
    _validate(db, merged)
    if any(k in changes for k in CONTACT_FIELDS):
        _guard_duplicates(db, normalised_identifiers(merged["primary_email"], merged["primary_phone"],
                                                     merged["linkedin_url"]),
                          exclude=c.id, allow_phone_match=allow_phone_match)
    changed = [k for k in FIELDS if k in changes and getattr(c, k) != changes[k]]
    for k in changed:
        setattr(c, k, changes[k])
    changed += _set_lists(db, c, skills, employments, educations)
    if changed:
        c.version += 1
        _sync_primary_identifiers(db, c)
        refresh_search_doc(db, c.id)
        # Field NAMES only: values may be personal data and the audit log is permanent.
        audit.record(db, "candidate.updated", actor_id=actor.user_id, entity_type="candidate", entity_id=c.id,
                     after={"fields": changed}, ip=actor.ip)
    db.commit()
    if changed:
        dedupe.scan_safely(db, c.id)
    return c


def mark_verified(db: DbSession, actor: Principal, candidate_id: uuid.UUID) -> Candidate:
    c = get_candidate(db, candidate_id)
    c.last_verified_at = utcnow()
    audit.record(db, "candidate.verified", actor_id=actor.user_id, entity_type="candidate", entity_id=c.id, ip=actor.ip)
    db.commit()
    return c


# --- search --------------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class SearchFilters:
    q: str | None = None
    domain_id: uuid.UUID | None = None
    exp_min: Decimal | None = None
    exp_max: Decimal | None = None
    location: str | None = None
    max_notice_days: int | None = None
    skill_ids: Sequence[uuid.UUID] = ()
    availability: Sequence[str] = ()
    source: str | None = None
    owner_id: uuid.UUID | None = None


def search(db: DbSession, f: SearchFilters, *, limit: int, offset: int) -> tuple[list[Candidate], int]:
    stmt = select(Candidate).where(Candidate.status == "active")
    rank = None
    if f.q and f.q.strip():
        q = f.q.strip()
        tsq = func.websearch_to_tsquery("simple", q)
        ident = normalised_identifiers(q, q, q)
        ident_match = (exists().where(CandidateIdentifier.candidate_id == Candidate.id,
                                      or_(*[and_(CandidateIdentifier.kind == k, CandidateIdentifier.value == v)
                                            for k, v in ident]))
                       if ident else literal_column("false"))
        stmt = stmt.where(or_(Candidate.search_doc.op("@@")(tsq), Candidate.full_name.ilike(f"%{q}%"),
                              Candidate.code == q.upper(), ident_match))
        rank = func.ts_rank_cd(Candidate.search_doc, tsq)
    if f.domain_id:
        stmt = stmt.where(Candidate.domain_id == f.domain_id)
    if f.exp_min is not None:
        stmt = stmt.where(Candidate.total_exp_years >= f.exp_min)
    if f.exp_max is not None:
        stmt = stmt.where(Candidate.total_exp_years <= f.exp_max)
    if f.location:
        term = f"%{f.location.strip()}%"
        stmt = stmt.where(or_(Candidate.current_location.ilike(term),
                              func.array_to_string(Candidate.preferred_locations, " ").ilike(term)))
    if f.max_notice_days is not None:
        stmt = stmt.where(Candidate.notice_days <= f.max_notice_days)
    for skill_id in dict.fromkeys(f.skill_ids):  # candidate must have ALL listed skills
        stmt = stmt.where(exists().where(CandidateSkill.candidate_id == Candidate.id,
                                         CandidateSkill.skill_id == skill_id))
    if f.availability:
        stmt = stmt.where(Candidate.availability.in_(f.availability))
    if f.source:
        stmt = stmt.where(exists().where(CandidateSource.candidate_id == Candidate.id,
                                         CandidateSource.source == f.source))
    if f.owner_id:
        stmt = stmt.where(Candidate.owner_recruiter_id == f.owner_id)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    order = [rank.desc()] if rank is not None else []
    rows = db.scalars(stmt.order_by(*order, Candidate.updated_at.desc()).limit(limit).offset(offset))
    return list(rows), total


# --- resumes -------------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class ResumePreview:
    text: str
    suggestions: normalise.ContactSuggestions


@dataclass(frozen=True, slots=True)
class ResumeResult:
    resume: CandidateResume
    text: str
    suggestions: normalise.ContactSuggestions


def preview_resume(db: DbSession, scanner: Scanner, *, data: bytes, filename: str | None,
                   max_bytes: int) -> ResumePreview:
    """Check and read a resume WITHOUT storing it (to pre-fill a new candidate form)."""
    checked = files.check_upload(scanner, data=data, max_bytes=max_bytes)
    content = extract_text(data, checked.detected.media_type)
    return ResumePreview(content, normalise.suggest_contacts(content))


def upload_resume(db: DbSession, actor: Principal, candidate_id: uuid.UUID, storage: Storage, scanner: Scanner, *,
                  data: bytes, filename: str | None, max_bytes: int) -> ResumeResult:
    c = db.scalar(select(Candidate).where(Candidate.id == candidate_id).with_for_update())
    if c is None or c.status != "active":
        raise NotFound("Candidate not found.")
    accepted = files.accept_upload(db, storage, scanner, data=data, filename=filename, max_bytes=max_bytes,
                                   uploaded_by=actor.user_id)
    content = extract_text(accepted.data, accepted.file.media_type)
    resume = attach_resume(db, actor, c.id, accepted.file, content)
    db.commit()
    db.refresh(resume)
    dedupe.scan_safely(db, c.id)
    return ResumeResult(resume, content, normalise.suggest_contacts(content))


def attach_resume(db: DbSession, actor: Principal, candidate_id: uuid.UUID, file: StoredFile,
                  content: str) -> CandidateResume:
    """Make an already accepted file the candidate's current resume. The caller commits."""
    latest = db.scalar(select(func.max(CandidateResume.version)).where(CandidateResume.candidate_id == candidate_id))
    version = (latest or 0) + 1
    db.execute(update(CandidateResume).where(CandidateResume.candidate_id == candidate_id).values(is_current=False))
    resume = CandidateResume(candidate_id=candidate_id, file_id=file.id, version=version, is_current=True,
                             extracted_text=content or None, uploaded_by=actor.user_id)
    db.add(resume)
    refresh_search_doc(db, candidate_id)
    audit.record(db, "candidate.resume_uploaded", actor_id=actor.user_id, entity_type="candidate",
                 entity_id=candidate_id, after={"version": version, "file_id": str(file.id),
                                                "scan": file.scan_status}, ip=actor.ip)
    return resume


def resumes(db: DbSession, candidate_id: uuid.UUID) -> list[CandidateResume]:
    return list(db.scalars(select(CandidateResume).where(CandidateResume.candidate_id == candidate_id)
                           .order_by(CandidateResume.version.desc())).unique())


def get_resume(db: DbSession, candidate_id: uuid.UUID, resume_id: uuid.UUID) -> CandidateResume:
    r = db.get(CandidateResume, resume_id)
    if r is None or r.candidate_id != candidate_id:
        raise NotFound("Resume not found.")
    return r


# --- sources, notes, consent, reveal ------------------------------------------------------
def add_source(db: DbSession, actor: Principal, candidate_id: uuid.UUID, data: dict[str, Any]) -> CandidateSource:
    get_candidate(db, candidate_id)
    src = CandidateSource(candidate_id=candidate_id, sourced_by=actor.user_id, **data)
    db.add(src)
    audit.record(db, "candidate.source_added", actor_id=actor.user_id, entity_type="candidate",
                 entity_id=candidate_id, after={"source": data["source"]}, ip=actor.ip)
    db.commit()
    return src


def sources(db: DbSession, candidate_id: uuid.UUID) -> list[CandidateSource]:
    return list(db.scalars(select(CandidateSource).where(CandidateSource.candidate_id == candidate_id)
                           .order_by(CandidateSource.sourced_at.desc())))


def add_note(db: DbSession, actor: Principal, candidate_id: uuid.UUID, body: str,
             application_id: uuid.UUID | None = None) -> CandidateNote:
    get_candidate(db, candidate_id)
    note = CandidateNote(candidate_id=candidate_id, application_id=application_id, body=body, author_id=actor.user_id)
    db.add(note)
    db.commit()
    return note


def notes(db: DbSession, candidate_id: uuid.UUID) -> list[CandidateNote]:
    return list(db.scalars(select(CandidateNote).where(CandidateNote.candidate_id == candidate_id)
                           .order_by(CandidateNote.created_at.desc())))


def record_consent(db: DbSession, actor: Principal, candidate_id: uuid.UUID, data: dict[str, Any]) -> CandidateConsent:
    c = get_candidate(db, candidate_id)
    consent = CandidateConsent(candidate_id=c.id, recorded_by=actor.user_id, **data)
    db.add(consent)
    if data["state"] == "withdrawn" and data["purpose"] == "recruitment" and data["channel"] == "any":
        c.do_not_contact = True  # withdrawing all recruitment contact stops outreach immediately
    audit.record(db, "candidate.consent_recorded", actor_id=actor.user_id, entity_type="candidate", entity_id=c.id,
                 after={"purpose": data["purpose"], "channel": data["channel"], "state": data["state"]}, ip=actor.ip)
    db.commit()
    return consent


def consents(db: DbSession, candidate_id: uuid.UUID) -> list[CandidateConsent]:
    return list(db.scalars(select(CandidateConsent).where(CandidateConsent.candidate_id == candidate_id)
                           .order_by(CandidateConsent.recorded_at.desc())))


def reveal_contact(db: DbSession, actor: Principal, candidate_id: uuid.UUID, reason: str) -> None:
    c = get_candidate(db, candidate_id)
    db.add(ContactReveal(candidate_id=c.id, user_id=actor.user_id, reason=reason))
    audit.record(db, "candidate.contact_revealed", actor_id=actor.user_id, entity_type="candidate", entity_id=c.id,
                 after={"reason": reason[:300]}, ip=actor.ip)
    db.commit()
