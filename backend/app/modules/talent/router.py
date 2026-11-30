"""Candidates: /api/v1/candidates/*"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import PermissionDenied
from app.modules.files import service as files
from app.modules.files.scanner import Scanner, get_scanner
from app.modules.files.storage import Storage, get_storage
from app.modules.identity.deps import DbDep, require_permission
from app.modules.identity.principal import Principal
from app.modules.pipeline import service as pipeline
from app.modules.pipeline.schemas import CandidateApplicationOut, application_stage
from app.modules.requirements.service import domain_names, user_names
from app.modules.talent import normalise, service
from app.modules.talent.models import Candidate, CandidateResume
from app.modules.talent.privacy import Access, access_for
from app.modules.talent.schemas import (
    AccessOut,
    Availability,
    CandidateCreateIn,
    CandidateOut,
    CandidatePageOut,
    CandidateSummaryOut,
    CandidateUpdateIn,
    ConsentIn,
    ConsentOut,
    DuplicateOut,
    EducationOut,
    EmploymentOut,
    NoteIn,
    NoteOut,
    ResumeOut,
    ResumePreviewOut,
    ResumeUploadOut,
    RevealIn,
    SkillOut,
    Source,
    SourceIn,
    SourceOut,
    SuggestionsOut,
)

router = APIRouter(prefix="/candidates", tags=["candidates"])

CanView = Annotated[Principal, Depends(require_permission("candidate.view"))]
CanEdit = Annotated[Principal, Depends(require_permission("candidate.edit"))]
CanReveal = Annotated[Principal, Depends(require_permission("candidate.reveal_contact"))]
StorageDep = Annotated[Storage, Depends(get_storage)]
ScannerDep = Annotated[Scanner, Depends(get_scanner)]


def _max_bytes() -> int:
    return get_settings().max_upload_mb * 1024 * 1024


def _suggestions(s: normalise.ContactSuggestions) -> SuggestionsOut:
    return SuggestionsOut(emails=s.emails, phones=s.phones, linkedin_urls=s.linkedin_urls)


def candidate_out(db: DbDep, principal: Principal, c: Candidate, access: Access | None = None) -> CandidateOut:
    access = access or access_for(db, principal, [c])[c.id]
    names = user_names(db, {c.owner_recruiter_id} if c.owner_recruiter_id else set())
    domains = domain_names(db, {x for x in (c.domain_id, c.subdomain_id) if x})
    return CandidateOut(
        id=c.id, code=c.code, status=c.status, merged_into_id=c.merged_into_id, full_name=c.full_name,
        primary_email=c.primary_email if access.contact else normalise.mask_email(c.primary_email),
        primary_phone=c.primary_phone if access.contact else normalise.mask_phone(c.primary_phone),
        linkedin_url=c.linkedin_url if access.contact else None,
        current_location=c.current_location, preferred_locations=list(c.preferred_locations or []),
        total_exp_years=c.total_exp_years, relevant_exp_years=c.relevant_exp_years,
        current_employer=c.current_employer, current_title=c.current_title,
        domain_id=c.domain_id, domain_name=domains.get(c.domain_id) if c.domain_id else None,
        subdomain_id=c.subdomain_id, subdomain_name=domains.get(c.subdomain_id) if c.subdomain_id else None,
        current_ctc=c.current_ctc if access.compensation else None,
        expected_ctc=c.expected_ctc if access.compensation else None,
        notice_days=c.notice_days, availability=c.availability, summary=c.summary,
        owner_recruiter_id=c.owner_recruiter_id,
        owner_name=names.get(c.owner_recruiter_id) if c.owner_recruiter_id else None,
        do_not_contact=c.do_not_contact, last_verified_at=c.last_verified_at, created_at=c.created_at,
        updated_at=c.updated_at, version=c.version,
        skills=sorted((SkillOut(skill_id=s.skill_id, name=s.skill.name, category=s.skill.category, years=s.years)
                       for s in c.skills), key=lambda s: s.name.lower()),
        employments=[EmploymentOut(employer=e.employer, title=e.title, start_date=e.start_date, end_date=e.end_date,
                                   summary=e.summary) for e in c.employments],
        educations=[EducationOut(degree=e.degree, specialisation=e.specialisation, institute=e.institute,
                                 grad_year=e.grad_year) for e in c.educations],
        access=AccessOut(contact=access.contact, compensation=access.compensation, basis=access.basis),
    )


def _resume_out(db: DbDep, r: CandidateResume, names: dict[uuid.UUID, str] | None = None) -> ResumeOut:
    names = names if names is not None else user_names(db, {r.uploaded_by} if r.uploaded_by else set())
    return ResumeOut(id=r.id, version=r.version, is_current=r.is_current, file_name=r.file.original_name,
                     media_type=r.file.media_type, size_bytes=r.file.size_bytes, scan_status=r.file.scan_status,
                     uploaded_by_name=names.get(r.uploaded_by) if r.uploaded_by else None, created_at=r.created_at)


# --- search and create ---------------------------------------------------------------------
@router.get("")
def search_candidates(
    principal: CanView, db: DbDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    domain_id: uuid.UUID | None = None,
    exp_min: Annotated[Decimal | None, Query(ge=0, le=50)] = None,
    exp_max: Annotated[Decimal | None, Query(ge=0, le=50)] = None,
    location: Annotated[str | None, Query(max_length=100)] = None,
    max_notice_days: Annotated[int | None, Query(ge=0, le=365)] = None,
    skill: Annotated[list[uuid.UUID] | None, Query(max_length=10)] = None,
    availability: Annotated[list[Availability] | None, Query()] = None,
    source: Source | None = None,
    mine: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CandidatePageOut:
    filters = service.SearchFilters(q=q, domain_id=domain_id, exp_min=exp_min, exp_max=exp_max, location=location,
                                    max_notice_days=max_notice_days, skill_ids=skill or (),
                                    availability=availability or (), source=source,
                                    owner_id=principal.user_id if mine else None)
    rows, total = service.search(db, filters, limit=limit, offset=offset)
    access = access_for(db, principal, rows)
    owners = user_names(db, {c.owner_recruiter_id for c in rows if c.owner_recruiter_id})
    domains = domain_names(db, {c.domain_id for c in rows if c.domain_id})
    with_resume = set(db.scalars(select(CandidateResume.candidate_id).where(
        CandidateResume.candidate_id.in_([c.id for c in rows]), CandidateResume.is_current.is_(True))))
    items = []
    for c in rows:
        a = access[c.id]
        items.append(CandidateSummaryOut(
            id=c.id, code=c.code, full_name=c.full_name, current_title=c.current_title,
            current_employer=c.current_employer, current_location=c.current_location,
            total_exp_years=c.total_exp_years, domain_name=domains.get(c.domain_id) if c.domain_id else None,
            notice_days=c.notice_days, availability=c.availability,
            skills=sorted(s.skill.name for s in c.skills)[:8],
            primary_email=c.primary_email if a.contact else normalise.mask_email(c.primary_email),
            primary_phone=c.primary_phone if a.contact else normalise.mask_phone(c.primary_phone),
            owner_name=owners.get(c.owner_recruiter_id) if c.owner_recruiter_id else None,
            do_not_contact=c.do_not_contact, has_resume=c.id in with_resume, updated_at=c.updated_at,
            contact_masked=not a.contact,
        ))
    return CandidatePageOut(items=items, total=total)


@router.get("/check-duplicates")
def check_duplicates(_: CanView, db: DbDep,
                     email: Annotated[str | None, Query(max_length=254)] = None,
                     phone: Annotated[str | None, Query(max_length=25)] = None,
                     linkedin: Annotated[str | None, Query(max_length=300)] = None,
                     exclude: uuid.UUID | None = None) -> list[DuplicateOut]:
    matches = service.find_duplicates(db, service.normalised_identifiers(email, phone, linkedin), exclude)
    return [DuplicateOut(candidate_id=m.candidate_id, code=m.code, full_name=m.full_name, kind=m.kind)
            for m in matches]


@router.post("/resume-preview")
def resume_preview(_: CanEdit, db: DbDep, scanner: ScannerDep,
                   file: Annotated[UploadFile, File()]) -> ResumePreviewOut:
    data = file.file.read(_max_bytes() + 1)
    result = service.preview_resume(db, scanner, data=data, filename=file.filename, max_bytes=_max_bytes())
    return ResumePreviewOut(text_found=bool(result.text), text_excerpt=result.text[:3000],
                            suggestions=_suggestions(result.suggestions))


@router.post("", status_code=status.HTTP_201_CREATED)
def create_candidate(body: CandidateCreateIn, actor: CanEdit, db: DbDep) -> CandidateOut:
    values = body.model_dump(exclude={"skills", "employments", "educations", "source", "allow_phone_match"})
    c = service.create_candidate(db, actor, service.NewCandidate(
        values=values, skills=[s.model_dump() for s in body.skills],
        employments=[e.model_dump() for e in body.employments], educations=[e.model_dump() for e in body.educations],
        source=body.source.model_dump() if body.source else None, allow_phone_match=body.allow_phone_match))
    return candidate_out(db, actor, c)


# --- one candidate ---------------------------------------------------------------------------
@router.get("/{candidate_id}")
def get_candidate(candidate_id: uuid.UUID, principal: CanView, db: DbDep) -> CandidateOut:
    return candidate_out(db, principal, service.get_candidate(db, candidate_id))


@router.patch("/{candidate_id}")
def update_candidate(candidate_id: uuid.UUID, body: CandidateUpdateIn, actor: CanEdit, db: DbDep) -> CandidateOut:
    current = service.get_candidate(db, candidate_id)
    access = access_for(db, actor, [current])[current.id]
    private = {"primary_email", "primary_phone", "linkedin_url"} if not access.contact else set()
    private |= {"current_ctc", "expected_ctc"} if not access.compensation else set()
    if private & body.model_fields_set:  # you cannot change what you are not allowed to see
        raise PermissionDenied("You cannot change contact or CTC details you are not allowed to see.")
    changes = body.model_dump(exclude_unset=True,
                              exclude={"version", "skills", "employments", "educations", "allow_phone_match"})
    c = service.update_candidate(
        db, actor, candidate_id, body.version, changes,
        skills=[s.model_dump() for s in body.skills] if body.skills is not None else None,
        employments=[e.model_dump() for e in body.employments] if body.employments is not None else None,
        educations=[e.model_dump() for e in body.educations] if body.educations is not None else None,
        allow_phone_match=body.allow_phone_match)
    db.refresh(c)
    return candidate_out(db, actor, c)


@router.post("/{candidate_id}/verify")
def verify(candidate_id: uuid.UUID, actor: CanEdit, db: DbDep) -> CandidateOut:
    return candidate_out(db, actor, service.mark_verified(db, actor, candidate_id))


@router.post("/{candidate_id}/reveal")
def reveal(candidate_id: uuid.UUID, body: RevealIn, actor: CanReveal, db: DbDep) -> CandidateOut:
    service.reveal_contact(db, actor, candidate_id, body.reason)
    return candidate_out(db, actor, service.get_candidate(db, candidate_id))


# --- resumes ---------------------------------------------------------------------------------
@router.get("/{candidate_id}/resumes")
def list_resumes(candidate_id: uuid.UUID, principal: CanView, db: DbDep) -> list[ResumeOut]:
    service.get_candidate(db, candidate_id)
    rows = service.resumes(db, candidate_id)
    names = user_names(db, {r.uploaded_by for r in rows if r.uploaded_by})
    return [_resume_out(db, r, names) for r in rows]


@router.post("/{candidate_id}/resumes", status_code=status.HTTP_201_CREATED)
def upload_resume(candidate_id: uuid.UUID, actor: CanEdit, db: DbDep, storage: StorageDep, scanner: ScannerDep,
                  file: Annotated[UploadFile, File()]) -> ResumeUploadOut:
    data = file.file.read(_max_bytes() + 1)
    result = service.upload_resume(db, actor, candidate_id, storage, scanner, data=data, filename=file.filename,
                                   max_bytes=_max_bytes())
    assert result.resume is not None
    return ResumeUploadOut(resume=_resume_out(db, result.resume), text_found=bool(result.text),
                           suggestions=_suggestions(result.suggestions))


@router.get("/{candidate_id}/resumes/{resume_id}/download")
def download_resume(candidate_id: uuid.UUID, resume_id: uuid.UUID, principal: CanView, db: DbDep,
                    storage: StorageDep) -> Response:
    c = service.get_candidate(db, candidate_id)
    if not access_for(db, principal, [c])[c.id].contact:  # a resume shows contact details
        raise PermissionDenied("Reveal the candidate's contact details first; the resume contains them.")
    r = service.get_resume(db, candidate_id, resume_id)
    data = files.read_for_download(storage, r.file)
    name = f"{c.code} {r.file.original_name}"
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
    return Response(content=data, media_type=r.file.media_type, headers={
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "X-Content-Type-Options": "nosniff",
    })


# --- sources, notes, consent, applications -------------------------------------------------------
@router.get("/{candidate_id}/sources")
def list_sources(candidate_id: uuid.UUID, _: CanView, db: DbDep) -> list[SourceOut]:
    rows = service.sources(db, candidate_id)
    names = user_names(db, {s.sourced_by for s in rows if s.sourced_by})
    return [SourceOut(id=s.id, source=s.source, external_id=s.external_id, external_url=s.external_url,
                      requirement_id=s.requirement_id, note=s.note,
                      sourced_by_name=names.get(s.sourced_by) if s.sourced_by else None, sourced_at=s.sourced_at)
            for s in rows]


@router.post("/{candidate_id}/sources", status_code=status.HTTP_201_CREATED)
def add_source(candidate_id: uuid.UUID, body: SourceIn, actor: CanEdit, db: DbDep) -> list[SourceOut]:
    service.add_source(db, actor, candidate_id, body.model_dump())
    return list_sources(candidate_id, actor, db)


@router.get("/{candidate_id}/notes")
def list_notes(candidate_id: uuid.UUID, _: CanView, db: DbDep) -> list[NoteOut]:
    rows = service.notes(db, candidate_id)
    names = user_names(db, {n.author_id for n in rows if n.author_id})
    return [NoteOut(id=n.id, body=n.body, application_id=n.application_id,
                    author_name=names.get(n.author_id) if n.author_id else None, created_at=n.created_at)
            for n in rows]


@router.post("/{candidate_id}/notes", status_code=status.HTTP_201_CREATED)
def add_note(candidate_id: uuid.UUID, body: NoteIn, actor: CanEdit, db: DbDep) -> list[NoteOut]:
    service.add_note(db, actor, candidate_id, body.body, body.application_id)
    return list_notes(candidate_id, actor, db)


@router.get("/{candidate_id}/consents")
def list_consents(candidate_id: uuid.UUID, _: CanView, db: DbDep) -> list[ConsentOut]:
    rows = service.consents(db, candidate_id)
    names = user_names(db, {c.recorded_by for c in rows if c.recorded_by})
    return [ConsentOut(id=c.id, purpose=c.purpose, channel=c.channel, state=c.state, evidence=c.evidence,
                       recorded_by_name=names.get(c.recorded_by) if c.recorded_by else None,
                       recorded_at=c.recorded_at) for c in rows]


@router.post("/{candidate_id}/consents", status_code=status.HTTP_201_CREATED)
def record_consent(candidate_id: uuid.UUID, body: ConsentIn, actor: CanEdit, db: DbDep) -> list[ConsentOut]:
    service.record_consent(db, actor, candidate_id, body.model_dump())
    return list_consents(candidate_id, actor, db)


@router.get("/{candidate_id}/applications")
def candidate_applications(candidate_id: uuid.UUID, principal: CanView, db: DbDep) -> list[CandidateApplicationOut]:
    service.get_candidate(db, candidate_id)
    views = pipeline.for_candidate(db, principal, candidate_id)
    names = user_names(db, {v.application.recruiter_id for v in views if v.application.recruiter_id})
    return [CandidateApplicationOut(
        id=v.application.id, requirement_id=v.application.requirement_id, requirement_code=v.requirement_code,
        requirement_title=v.requirement_title, client_name=v.client_name, requirement_status=v.requirement_status,
        requirement_visible=v.requirement_visible, stage=application_stage(v.application.stage),
        recruiter_name=names.get(v.application.recruiter_id) if v.application.recruiter_id else None,
        origin=v.application.origin, stage_changed_at=v.application.stage_changed_at,
        created_at=v.application.created_at) for v in views]
