"""Candidate communication: mailboxes, templates, messages, approvals and settings."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from app.modules.ai.providers import AIProvider, get_provider
from app.modules.comms import render, service
from app.modules.comms.models import Communication, CommunicationTemplate, Mailbox
from app.modules.comms.transport import Transport, get_transport
from app.modules.identity.deps import CurrentPrincipal, DbDep, require_permission
from app.modules.identity.models import User
from app.modules.identity.principal import Principal
from app.modules.requirements.models import JobRequirement
from app.modules.talent.models import Candidate
from app.modules.talent.privacy import access_for

router = APIRouter(tags=["communications"])

CanDraft = Annotated[Principal, Depends(require_permission("message.draft"))]
CanApprove = Annotated[Principal, Depends(require_permission("message.approve"))]
CanView = Annotated[Principal, Depends(require_permission("candidate.view"))]
CanSettings = Annotated[Principal, Depends(require_permission("settings.manage"))]
TransportDep = Annotated[Transport, Depends(get_transport)]
ProviderDep = Annotated[AIProvider, Depends(get_provider)]
Channel = Literal["email", "whatsapp", "linkedin", "phone"]
Purpose = Literal["outreach", "screening_invite", "interview_invite", "follow_up", "update", "other"]


# --- mailbox ---------------------------------------------------------------------------------
class MailboxIn(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=200)
    smtp_host: str = Field(min_length=3, max_length=200, pattern=r"^[A-Za-z0-9.-]+$")
    smtp_port: int = Field(465, ge=1, le=65535)
    smtp_security: Literal["ssl", "starttls"] = "ssl"
    imap_host: str | None = Field(None, max_length=200, pattern=r"^[A-Za-z0-9.-]+$")
    imap_port: int | None = Field(993, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=254)
    password: str | None = Field(None, min_length=1, max_length=200)


class MailboxOut(BaseModel):
    email: str
    display_name: str
    smtp_host: str
    smtp_port: int
    smtp_security: str
    imap_host: str | None
    imap_port: int | None
    username: str
    status: str
    last_error: str | None
    verified_at: datetime | None
    last_polled_at: datetime | None


def _mailbox_out(mb: Mailbox) -> MailboxOut:
    return MailboxOut(email=mb.email, display_name=mb.display_name, smtp_host=mb.smtp_host, smtp_port=mb.smtp_port,
                      smtp_security=mb.smtp_security, imap_host=mb.imap_host, imap_port=mb.imap_port,
                      username=mb.username, status=mb.status, last_error=mb.last_error, verified_at=mb.verified_at,
                      last_polled_at=mb.last_polled_at)


class MailboxStatusOut(BaseModel):
    mailbox: MailboxOut | None
    company_mailbox: bool  # recruiters without their own mailbox send through it


@router.get("/me/mailbox", response_model=MailboxStatusOut)
def get_mailbox(principal: CanDraft, db: DbDep) -> MailboxStatusOut:
    mb = service.my_mailbox(db, principal.user_id)
    return MailboxStatusOut(mailbox=_mailbox_out(mb) if mb else None, company_mailbox=service.org_account() is not None)


@router.put("/me/mailbox", response_model=MailboxOut)
def put_mailbox(body: MailboxIn, actor: CanDraft, db: DbDep) -> MailboxOut:
    data = body.model_dump(exclude={"password"})
    data["email"] = str(data["email"]).lower()
    if not data.get("imap_host"):
        data["imap_host"], data["imap_port"] = None, None
    return _mailbox_out(service.save_mailbox(db, actor, data, body.password))


@router.post("/me/mailbox/verify", response_model=MailboxOut)
def verify_mailbox(actor: CanDraft, db: DbDep, transport: TransportDep) -> MailboxOut:
    return _mailbox_out(service.verify_mailbox(db, actor, transport))


@router.delete("/me/mailbox", status_code=status.HTTP_204_NO_CONTENT)
def delete_mailbox(actor: CanDraft, db: DbDep) -> Response:
    service.delete_mailbox(db, actor)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- templates -------------------------------------------------------------------------------
class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    channel: Channel
    purpose: Purpose
    subject: str | None = Field(None, max_length=200)
    body: str = Field(min_length=1, max_length=5000)
    status: Literal["active", "archived"] = "active"


class TemplateOut(BaseModel):
    id: uuid.UUID
    name: str
    channel: str
    purpose: str
    subject: str | None
    body: str
    status: str
    version: int
    updated_at: datetime


def _template_out(t: CommunicationTemplate) -> TemplateOut:
    return TemplateOut(id=t.id, name=t.name, channel=t.channel, purpose=t.purpose, subject=t.subject, body=t.body,
                       status=t.status, version=t.version, updated_at=t.updated_at)


@router.get("/message-templates", response_model=list[TemplateOut])
def list_templates(principal: CanDraft, db: DbDep, all: bool = False) -> list[TemplateOut]:
    return [_template_out(t) for t in service.templates(db, include_archived=all and principal.can("message.approve"))]


@router.post("/message-templates", response_model=TemplateOut, status_code=status.HTTP_201_CREATED)
def create_template(body: TemplateIn, actor: CanApprove, db: DbDep) -> TemplateOut:
    return _template_out(service.save_template(db, actor, None, body.model_dump()))


@router.put("/message-templates/{template_id}", response_model=TemplateOut)
def update_template(template_id: uuid.UUID, body: TemplateIn, actor: CanApprove, db: DbDep) -> TemplateOut:
    return _template_out(service.save_template(db, actor, template_id, body.model_dump()))


@router.get("/message-placeholders", response_model=dict[str, str])
def placeholders(_: CanDraft) -> dict[str, str]:
    return render.PLACEHOLDERS


# --- settings --------------------------------------------------------------------------------
@router.get("/admin/messaging", response_model=service.MessagingSettings)
def get_messaging(_: CanSettings, db: DbDep) -> service.MessagingSettings:
    return service.load_settings(db)


@router.put("/admin/messaging", response_model=service.MessagingSettings)
def put_messaging(body: service.MessagingSettings, actor: CanSettings, db: DbDep) -> service.MessagingSettings:
    return service.save_settings(db, actor, body)


# --- messages --------------------------------------------------------------------------------
class ProblemOut(BaseModel):
    code: str
    message: str
    blocking: bool


class PreviewIn(BaseModel):
    candidate_id: uuid.UUID
    channel: Channel
    requirement_id: uuid.UUID | None = None
    subject: str | None = Field(None, max_length=300)
    body: str = Field(max_length=10_000)
    invite: service.InviteIn | None = None


class PreviewOut(BaseModel):
    subject: str | None
    body: str
    missing: list[str]
    problems: list[ProblemOut]
    whatsapp_url: str | None


@router.post("/communications/preview", response_model=PreviewOut)
def preview(body: PreviewIn, actor: CanDraft, db: DbDep) -> PreviewOut:
    p = service.preview(db, actor, candidate_id=body.candidate_id, channel=body.channel,
                        requirement_id=body.requirement_id, subject=body.subject, body=body.body, invite=body.invite)
    return PreviewOut(subject=p.subject, body=p.body, missing=p.missing, whatsapp_url=p.whatsapp_url,
                      problems=[ProblemOut(code=x.code, message=x.message, blocking=x.blocking) for x in p.problems])


class DraftIn(PreviewIn):
    purpose: Purpose = "outreach"
    template_id: uuid.UUID | None = None
    ai_drafted: bool = False


class CommOut(BaseModel):
    id: uuid.UUID
    candidate_id: uuid.UUID
    candidate_name: str
    candidate_code: str
    requirement_id: uuid.UUID | None
    requirement_title: str | None
    channel: str
    direction: str
    purpose: str
    status: str
    subject: str | None
    body: str
    ai_drafted: bool
    to_address: str | None
    from_address: str | None
    invite: dict[str, Any] | None
    opt_out: bool
    bulk_batch_id: uuid.UUID | None
    scheduled_for: datetime | None
    sent_at: datetime | None
    error: str | None
    review_note: str | None
    created_by_name: str | None
    approved_by_name: str | None
    created_at: datetime


def _comms_out(db: DbDep, principal: Principal, items: list[Communication]) -> list[CommOut]:
    cands = {c.id: c for c in db.scalars(select(Candidate).where(Candidate.id.in_({i.candidate_id for i in items})))}
    reqs = {r.id: r.title for r in db.scalars(select(JobRequirement).where(
        JobRequirement.id.in_({i.requirement_id for i in items if i.requirement_id})))}
    user_ids = {u for i in items for u in (i.created_by, i.approved_by) if u}
    users = {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_(user_ids)))} if user_ids else {}
    access = access_for(db, principal, list(cands.values())) if cands else {}
    out = []
    for i in items:
        c = cands[i.candidate_id]
        visible = access.get(c.id) is not None and access[c.id].contact
        # Addresses are contact details: masked like the profile for people without contact access.
        to_addr = i.to_address if visible or i.direction == "inbound" else ("hidden" if i.to_address else None)
        from_addr = i.from_address if visible or i.direction == "outbound" else "hidden"
        out.append(CommOut(
            id=i.id, candidate_id=c.id, candidate_name=c.full_name, candidate_code=c.code,
            requirement_id=i.requirement_id, requirement_title=reqs.get(i.requirement_id) if i.requirement_id else None,
            channel=i.channel, direction=i.direction, purpose=i.purpose, status=i.status, subject=i.subject,
            body=i.body, ai_drafted=i.ai_drafted, to_address=to_addr, from_address=from_addr, invite=i.invite,
            opt_out=i.opt_out, bulk_batch_id=i.bulk_batch_id, scheduled_for=i.scheduled_for, sent_at=i.sent_at,
            error=i.error,
            review_note=i.review_note, created_by_name=users.get(i.created_by) if i.created_by else None,
            approved_by_name=users.get(i.approved_by) if i.approved_by else None, created_at=i.created_at))
    return out


def _one(db: DbDep, principal: Principal, comm: Communication) -> CommOut:
    return _comms_out(db, principal, [comm])[0]


@router.post("/communications", response_model=CommOut, status_code=status.HTTP_201_CREATED)
def create_draft(body: DraftIn, actor: CanDraft, db: DbDep) -> CommOut:
    comm = service.create_draft(db, actor, candidate_id=body.candidate_id, channel=body.channel, purpose=body.purpose,
                                requirement_id=body.requirement_id, template_id=body.template_id,
                                subject=body.subject, body=body.body, invite=body.invite, ai_drafted=body.ai_drafted)
    return _one(db, actor, comm)


class DraftEditIn(BaseModel):
    subject: str | None = Field(None, max_length=300)
    body: str = Field(min_length=1, max_length=10_000)


@router.patch("/communications/{comm_id}", response_model=CommOut)
def update_draft(comm_id: uuid.UUID, body: DraftEditIn, actor: CanDraft, db: DbDep) -> CommOut:
    return _one(db, actor, service.update_draft(db, actor, comm_id, subject=body.subject, body=body.body))


@router.post("/communications/{comm_id}/send", response_model=CommOut)
def send(comm_id: uuid.UUID, actor: CanDraft, db: DbDep, transport: TransportDep) -> CommOut:
    comm = service.send(db, actor, comm_id)
    if comm.status == "queued":
        service.deliver_due(db, transport, only=comm.id)  # sent now unless quiet hours apply
        db.refresh(comm)
    return _one(db, actor, comm)


@router.post("/communications/{comm_id}/cancel", response_model=CommOut)
def cancel(comm_id: uuid.UUID, actor: CanDraft, db: DbDep) -> CommOut:
    return _one(db, actor, service.cancel(db, actor, comm_id))


@router.post("/communications/{comm_id}/retry", response_model=CommOut)
def retry(comm_id: uuid.UUID, actor: CanDraft, db: DbDep, transport: TransportDep) -> CommOut:
    comm = service.retry(db, actor, comm_id)
    service.deliver_due(db, transport, only=comm.id)
    db.refresh(comm)
    return _one(db, actor, comm)


class LogIn(BaseModel):
    candidate_id: uuid.UUID
    channel: Literal["whatsapp", "linkedin", "phone"]
    direction: Literal["outbound", "inbound"] = "outbound"
    purpose: Purpose = "other"
    requirement_id: uuid.UUID | None = None
    body: str = Field(min_length=1, max_length=5000)


@router.post("/communications/log", response_model=CommOut, status_code=status.HTTP_201_CREATED)
def log_manual(body: LogIn, actor: CanDraft, db: DbDep) -> CommOut:
    comm = service.log_manual(db, actor, candidate_id=body.candidate_id, channel=body.channel,
                              direction=body.direction, purpose=body.purpose, requirement_id=body.requirement_id,
                              body=body.body)
    return _one(db, actor, comm)


class AIDraftIn(BaseModel):
    candidate_id: uuid.UUID
    requirement_id: uuid.UUID | None = None
    channel: Channel = "email"
    purpose: Purpose = "outreach"
    instructions: str = Field("", max_length=1000)


class AIDraftOut(BaseModel):
    subject: str
    body: str
    unknown_placeholders: list[str]


@router.post("/communications/ai-draft", response_model=AIDraftOut)
def ai_draft(body: AIDraftIn, actor: CanDraft, db: DbDep, provider: ProviderDep) -> AIDraftOut:
    d = service.ai_draft(db, provider, actor, candidate_id=body.candidate_id, requirement_id=body.requirement_id,
                         channel=body.channel, purpose=body.purpose, instructions=body.instructions)
    return AIDraftOut(subject=d.subject, body=d.body, unknown_placeholders=render.unknown_placeholders(
        f"{d.subject}\n{d.body}"))


@router.get("/candidates/{candidate_id}/communications", response_model=list[CommOut])
def candidate_messages(candidate_id: uuid.UUID, principal: CanView, db: DbDep) -> list[CommOut]:
    items = service.for_candidate(db, candidate_id)
    return _comms_out(db, principal, items) if items else []


@router.get("/communications", response_model=list[CommOut])
def my_messages(principal: CurrentPrincipal, db: DbDep,
                status_filter: Annotated[str | None, Query(alias="status", max_length=30)] = None) -> list[CommOut]:
    items = service.mine(db, principal, status_filter)
    return _comms_out(db, principal, items) if items else []


@router.get("/communications/approvals", response_model=list[CommOut])
def approvals(principal: CanApprove, db: DbDep) -> list[CommOut]:
    items = service.approvals(db)
    return _comms_out(db, principal, items) if items else []


@router.post("/communications/{comm_id}/approve", response_model=CommOut)
def approve(comm_id: uuid.UUID, actor: CanApprove, db: DbDep, transport: TransportDep) -> CommOut:
    comm = service.approve(db, actor, comm_id)
    service.deliver_due(db, transport, only=comm.id)
    db.refresh(comm)
    return _one(db, actor, comm)


class RejectIn(BaseModel):
    note: str = Field(min_length=1, max_length=500)


@router.post("/communications/{comm_id}/reject", response_model=CommOut)
def reject(comm_id: uuid.UUID, body: RejectIn, actor: CanApprove, db: DbDep) -> CommOut:
    return _one(db, actor, service.reject(db, actor, comm_id, body.note))
