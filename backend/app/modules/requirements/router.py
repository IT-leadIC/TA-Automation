"""Job requirements: /api/v1/requirements/*

Reading uses record scoping (recruiters: assigned only). Writing also requires the
permission; a manager can therefore edit any requirement, a recruiter none.
"""

from __future__ import annotations

import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status

from app.core.config import get_settings
from app.modules.files import service as files
from app.modules.files.scanner import Scanner, get_scanner
from app.modules.files.storage import Storage, get_storage
from app.modules.identity.deps import CurrentPrincipal, DbDep, require_permission
from app.modules.identity.principal import Principal
from app.modules.requirements import service
from app.modules.requirements.models import JobRequirement, RequirementDocument
from app.modules.requirements.schemas import (
    AssignableUserOut,
    AssignIn,
    AssignmentOut,
    AssignmentUpdateIn,
    DocumentOut,
    HistoryOut,
    Priority,
    RequirementCreateIn,
    RequirementOut,
    RequirementPageOut,
    RequirementSummaryOut,
    RequirementUpdateIn,
    SkillReqOut,
    Status,
    StatusChangeIn,
    UploadOut,
)

router = APIRouter(prefix="/requirements", tags=["requirements"])

CanManage = Annotated[Principal, Depends(require_permission("requirement.manage"))]
CanAssign = Annotated[Principal, Depends(require_permission("requirement.assign"))]
StorageDep = Annotated[Storage, Depends(get_storage)]
ScannerDep = Annotated[Scanner, Depends(get_scanner)]


def _documents_out(db: DbDep, docs: list[RequirementDocument]) -> list[DocumentOut]:
    names = service.user_names(db, {d.uploaded_by for d in docs if d.uploaded_by})
    return [DocumentOut(id=d.id, file_name=d.file.original_name, media_type=d.file.media_type,
                        size_bytes=d.file.size_bytes, scan_status=d.file.scan_status,
                        uploaded_by_name=names.get(d.uploaded_by) if d.uploaded_by else None,
                        created_at=d.created_at) for d in docs]


def requirement_out(db: DbDep, r: JobRequirement) -> RequirementOut:
    db.refresh(r)
    people = {a.recruiter_id for a in r.assignments} | ({r.created_by} if r.created_by else set())
    names = service.user_names(db, people)
    domains = service.domain_names(db, {x for x in (r.domain_id, r.subdomain_id) if x})
    return RequirementOut(
        id=r.id, code=r.code, title=r.title, client_id=r.client_id, client_name=r.client.name, status=r.status,
        priority=r.priority, domain_id=r.domain_id, domain_name=domains.get(r.domain_id) if r.domain_id else None,
        subdomain_id=r.subdomain_id,
        subdomain_name=domains.get(r.subdomain_id) if r.subdomain_id else None,
        exp_min=r.exp_min, exp_max=r.exp_max, ctc_min=r.ctc_min, ctc_max=r.ctc_max, currency=r.currency,
        locations=list(r.locations or []), work_mode=r.work_mode, employment_type=r.employment_type,
        vacancies=r.vacancies, notice_max_days=r.notice_max_days, education=r.education, deadline=r.deadline,
        sourcing_target=r.sourcing_target, jd_text=r.jd_text, internal_notes=r.internal_notes,
        skills=sorted((SkillReqOut(skill_id=s.skill_id, name=s.skill.name, category=s.skill.category,
                                   importance=s.importance, min_years=s.min_years) for s in r.skills),
                      key=lambda s: (s.importance != "mandatory", s.name.lower())),
        assignments=[AssignmentOut(id=a.id, recruiter_id=a.recruiter_id, recruiter_name=names.get(a.recruiter_id, "?"),
                                   is_lead=a.is_lead, sourcing_target=a.sourcing_target,
                                   submission_target=a.submission_target, assigned_at=a.assigned_at,
                                   unassigned_at=a.unassigned_at) for a in r.assignments],
        documents=_documents_out(db, service.documents(db, r.id)),
        created_by_name=names.get(r.created_by) if r.created_by else None,
        created_at=r.created_at, activated_at=r.activated_at, closed_at=r.closed_at, version=r.version,
    )


@router.get("")
def list_requirements(
    principal: CurrentPrincipal, db: DbDep,
    status_filter: Annotated[list[Status] | None, Query(alias="status")] = None,
    client_id: uuid.UUID | None = None,
    priority: Priority | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    assigned_to_me: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RequirementPageOut:
    rows, total = service.list_requirements(
        db, principal, service.ListFilters(status_filter, client_id, priority, q, assigned_to_me),
        limit=limit, offset=offset)
    recruiter_ids = {a.recruiter_id for r in rows for a in r.assignments if a.unassigned_at is None}
    names = service.user_names(db, recruiter_ids)
    domains = service.domain_names(db, {r.domain_id for r in rows if r.domain_id})
    items = [RequirementSummaryOut(
        id=r.id, code=r.code, title=r.title, client_id=r.client_id, client_name=r.client.name, status=r.status,
        priority=r.priority, domain_name=domains.get(r.domain_id) if r.domain_id else None, vacancies=r.vacancies,
        deadline=r.deadline, created_at=r.created_at, activated_at=r.activated_at,
        recruiters=[names.get(a.recruiter_id, "?") for a in r.assignments if a.unassigned_at is None],
    ) for r in rows]
    return RequirementPageOut(items=items, total=total)


@router.get("/assignable-users")
def assignable_users(_: CanAssign, db: DbDep) -> list[AssignableUserOut]:
    return [AssignableUserOut(id=u.id, full_name=u.full_name, email=u.email, roles=sorted(u.role_codes))
            for u in service.assignable_users(db)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_requirement(body: RequirementCreateIn, actor: CanManage, db: DbDep) -> RequirementOut:
    values = body.model_dump(exclude={"skills"})
    req = service.create_requirement(db, actor, values, [s.model_dump() for s in body.skills])
    return requirement_out(db, req)


@router.get("/{requirement_id}")
def get_requirement(requirement_id: uuid.UUID, principal: CurrentPrincipal, db: DbDep) -> RequirementOut:
    return requirement_out(db, service.get_visible(db, principal, requirement_id))


@router.patch("/{requirement_id}")
def update_requirement(requirement_id: uuid.UUID, body: RequirementUpdateIn, actor: CanManage,
                       db: DbDep) -> RequirementOut:
    changes = body.model_dump(exclude_unset=True, exclude={"version", "skills"})
    skills = [s.model_dump() for s in body.skills] if body.skills is not None else None
    req = service.update_requirement(db, actor, requirement_id, body.version, changes, skills)
    return requirement_out(db, req)


@router.post("/{requirement_id}/status")
def change_status(requirement_id: uuid.UUID, body: StatusChangeIn, actor: CanManage, db: DbDep) -> RequirementOut:
    req = service.change_status(db, actor, requirement_id, body.status, body.reason)
    return requirement_out(db, req)


@router.get("/{requirement_id}/history")
def status_history(requirement_id: uuid.UUID, principal: CurrentPrincipal, db: DbDep) -> list[HistoryOut]:
    service.get_visible(db, principal, requirement_id)
    rows = service.history(db, requirement_id)
    names = service.user_names(db, {h.changed_by for h in rows if h.changed_by})
    return [HistoryOut(from_status=h.from_status, to_status=h.to_status, reason=h.reason,
                       changed_by_name=names.get(h.changed_by) if h.changed_by else None, changed_at=h.changed_at)
            for h in rows]


@router.post("/{requirement_id}/assignments", status_code=status.HTTP_201_CREATED)
def assign(requirement_id: uuid.UUID, body: AssignIn, actor: CanAssign, db: DbDep) -> RequirementOut:
    service.assign(db, actor, requirement_id, recruiter_id=body.recruiter_id, is_lead=body.is_lead,
                   sourcing_target=body.sourcing_target, submission_target=body.submission_target)
    return requirement_out(db, service.get_visible(db, actor, requirement_id))


@router.patch("/{requirement_id}/assignments/{assignment_id}")
def update_assignment(requirement_id: uuid.UUID, assignment_id: uuid.UUID, body: AssignmentUpdateIn,
                      actor: CanAssign, db: DbDep) -> RequirementOut:
    service.update_assignment(db, actor, requirement_id, assignment_id, body.model_dump(exclude_unset=True))
    return requirement_out(db, service.get_visible(db, actor, requirement_id))


@router.delete("/{requirement_id}/assignments/{assignment_id}")
def unassign(requirement_id: uuid.UUID, assignment_id: uuid.UUID, actor: CanAssign, db: DbDep) -> RequirementOut:
    service.unassign(db, actor, requirement_id, assignment_id)
    return requirement_out(db, service.get_visible(db, actor, requirement_id))


@router.post("/{requirement_id}/documents", status_code=status.HTTP_201_CREATED)
def upload_document(requirement_id: uuid.UUID, actor: CanManage, db: DbDep, storage: StorageDep,
                    scanner: ScannerDep, file: Annotated[UploadFile, File()]) -> UploadOut:
    # Sync endpoint: database work and scanning run in the thread pool, not on the event loop.
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(max_bytes + 1)  # one byte more than allowed, to detect oversize files
    result = service.upload_jd(db, actor, requirement_id, storage, scanner, data=data, filename=file.filename,
                               max_bytes=max_bytes)
    req = service.get_visible(db, actor, requirement_id)
    return UploadOut(document=_documents_out(db, [result.document])[0], extracted_text=result.extracted_text,
                     applied_to_requirement=result.applied_to_requirement, version=req.version)


@router.get("/{requirement_id}/documents/{document_id}/download")
def download_document(requirement_id: uuid.UUID, document_id: uuid.UUID, principal: CurrentPrincipal, db: DbDep,
                      storage: StorageDep) -> Response:
    doc = service.get_document(db, principal, requirement_id, document_id)
    data = files.read_for_download(storage, doc.file)
    name = doc.file.original_name
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
    return Response(
        content=data, media_type=doc.file.media_type,
        headers={
            # Always a download, never rendered inline by the browser.
            "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
            "X-Content-Type-Options": "nosniff",
        },
    )
