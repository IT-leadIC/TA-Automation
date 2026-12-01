"""Hiring steps: screening, approvals, client submissions, interviews, offers, joining, bulk actions."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.modules.ai.providers import AIProvider, get_provider
from app.modules.clients.models import ClientContact
from app.modules.comms import service as comms
from app.modules.comms.transport import Transport, get_transport
from app.modules.files.storage import Storage, get_storage
from app.modules.hiring import service
from app.modules.hiring.models import (
    ApprovalRequest,
    ClientSubmission,
    Interview,
    InterviewFeedback,
    JoiningRecord,
    Offer,
)
from app.modules.identity.deps import CurrentPrincipal, DbDep, require_permission
from app.modules.identity.models import User
from app.modules.identity.principal import Principal
from app.modules.requirements.service import user_names
from app.modules.talent.models import CandidateResume

router = APIRouter(tags=["hiring"])

ProviderDep = Annotated[AIProvider, Depends(get_provider)]
TransportDep = Annotated[Transport, Depends(get_transport)]
StorageDep = Annotated[Storage, Depends(get_storage)]
CanApproveMessages = Annotated[Principal, Depends(require_permission("message.approve"))]


def _aware(v: datetime) -> datetime:
    if v.tzinfo is None:
        raise ValueError("include the time zone")
    return v


# --- outputs ---------------------------------------------------------------------------------
class ScreeningOut(BaseModel):
    id: uuid.UUID
    recruiter_name: str | None
    questions: list[dict[str, str]]
    rating: int
    outcome: str
    notes: str | None
    created_at: datetime


class ApprovalOut(BaseModel):
    id: uuid.UUID
    kind: str
    status: str
    note: str | None
    requested_by_name: str | None
    decided_by_name: str | None
    decision_note: str | None
    created_at: datetime
    decided_at: datetime | None


class SubmissionOut(BaseModel):
    id: uuid.UUID
    status: str
    delivery: str
    contact_name: str | None
    contact_email: str | None
    profile_summary: str
    include_ctc: bool
    resume_id: uuid.UUID | None
    submitted_at: datetime | None
    client_feedback: str | None
    feedback_at: datetime | None


class FeedbackOut(BaseModel):
    id: uuid.UUID
    interviewer_name: str
    ratings: dict[str, int]
    recommendation: str
    comments: str | None
    created_at: datetime


class InterviewOut(BaseModel):
    id: uuid.UUID
    round_no: int
    round_type: str
    mode: str
    starts_at: datetime
    ends_at: datetime
    location: str | None
    interviewers: list[dict[str, Any]]
    status: str
    notes: str | None
    feedback: list[FeedbackOut]


class JoiningOut(BaseModel):
    id: uuid.UUID
    status: str
    expected_on: date | None
    joined_on: date | None
    note: str | None


class OfferOut(BaseModel):
    id: uuid.UUID
    status: str
    designation: str
    offered_ctc: Decimal | None  # hidden without CTC access
    expected_ctc: Decimal | None
    joining_date: date | None
    notes: str | None
    released_at: datetime | None
    responded_at: datetime | None
    decline_reason: str | None
    joining: JoiningOut | None


class OverviewOut(BaseModel):
    application_id: uuid.UUID
    candidate_id: uuid.UUID
    candidate_name: str
    candidate_code: str
    requirement_id: uuid.UUID
    requirement_title: str
    stage_code: str
    stage_name: str
    shortlist_status: str | None
    can_see_ctc: bool
    screenings: list[ScreeningOut]
    approvals: list[ApprovalOut]
    submissions: list[SubmissionOut]
    interviews: list[InterviewOut]
    offers: list[OfferOut]


def _sub_out(db: DbDep, s: ClientSubmission) -> SubmissionOut:
    contact = db.get(ClientContact, s.client_contact_id) if s.client_contact_id else None
    return SubmissionOut(id=s.id, status=s.status, delivery=s.delivery, contact_name=contact.name if contact else None,
                         contact_email=contact.email if contact else None, profile_summary=s.profile_summary,
                         include_ctc=s.include_ctc, resume_id=s.resume_id, submitted_at=s.submitted_at,
                         client_feedback=s.client_feedback, feedback_at=s.feedback_at)


def _fb_out(f: InterviewFeedback) -> FeedbackOut:
    return FeedbackOut(id=f.id, interviewer_name=f.interviewer_name, ratings=f.ratings,
                       recommendation=f.recommendation, comments=f.comments, created_at=f.created_at)


def _iv_out(i: Interview, fb: list[InterviewFeedback]) -> InterviewOut:
    return InterviewOut(id=i.id, round_no=i.round_no, round_type=i.round_type, mode=i.mode, starts_at=i.starts_at,
                        ends_at=i.ends_at, location=i.location, interviewers=i.interviewers, status=i.status,
                        notes=i.notes, feedback=[_fb_out(f) for f in fb])


def _join_out(j: JoiningRecord | None) -> JoiningOut | None:
    return JoiningOut(id=j.id, status=j.status, expected_on=j.expected_on, joined_on=j.joined_on,
                      note=j.note) if j else None


def _offer_out(o: Offer, j: JoiningRecord | None, ctc: bool) -> OfferOut:
    return OfferOut(id=o.id, status=o.status, designation=o.designation, offered_ctc=o.offered_ctc if ctc else None,
                    expected_ctc=o.expected_ctc if ctc else None, joining_date=o.joining_date, notes=o.notes,
                    released_at=o.released_at, responded_at=o.responded_at, decline_reason=o.decline_reason,
                    joining=_join_out(j))


@router.get("/applications/{application_id}/overview", response_model=OverviewOut)
def overview(application_id: uuid.UUID, principal: CurrentPrincipal, db: DbDep) -> OverviewOut:
    v = service.overview(db, principal, application_id)
    ids = {x for x in [*(s.recruiter_id for s in v.screenings), *(a.requested_by for a in v.approvals),
                       *(a.decided_by for a in v.approvals)] if x}
    names = user_names(db, ids)
    return OverviewOut(
        application_id=v.app.id, candidate_id=v.candidate.id, candidate_name=v.candidate.full_name,
        candidate_code=v.candidate.code, requirement_id=v.requirement.id, requirement_title=v.requirement.title,
        stage_code=v.app.stage.code, stage_name=v.app.stage.name,
        shortlist_status=service.shortlist_status(db, v.app.id), can_see_ctc=v.can_see_ctc,
        screenings=[ScreeningOut(id=s.id, recruiter_name=names.get(s.recruiter_id) if s.recruiter_id else None,
                                 questions=s.questions, rating=s.rating, outcome=s.outcome, notes=s.notes,
                                 created_at=s.created_at) for s in v.screenings],
        approvals=[_approval_out(a, names) for a in v.approvals],
        submissions=[_sub_out(db, s) for s in v.submissions],
        interviews=[_iv_out(i, fb) for i, fb in v.interviews],
        offers=[_offer_out(o, j, v.can_see_ctc) for o, j in v.offers])


def _approval_out(a: ApprovalRequest, names: dict[uuid.UUID, str]) -> ApprovalOut:
    return ApprovalOut(id=a.id, kind=a.kind, status=a.status, note=a.note,
                       requested_by_name=names.get(a.requested_by) if a.requested_by else None,
                       decided_by_name=names.get(a.decided_by) if a.decided_by else None,
                       decision_note=a.decision_note, created_at=a.created_at, decided_at=a.decided_at)


# --- screening -------------------------------------------------------------------------------
class QuestionsOut(BaseModel):
    questions: list[str]


@router.post("/applications/{application_id}/screening/questions", response_model=QuestionsOut)
def screening_questions(application_id: uuid.UUID, actor: CurrentPrincipal, db: DbDep,
                        provider: ProviderDep) -> QuestionsOut:
    return QuestionsOut(questions=service.suggest_questions(db, provider, actor, application_id))


class QA(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field("", max_length=2000)


class ScreeningIn(BaseModel):
    questions: list[QA] = Field(default_factory=list, max_length=30)
    rating: int = Field(ge=1, le=5)
    outcome: Literal["proceed", "hold", "not_proceed"]
    notes: str | None = Field(None, max_length=3000)


@router.post("/applications/{application_id}/screenings", response_model=ScreeningOut, status_code=201)
def record_screening(application_id: uuid.UUID, body: ScreeningIn, actor: CurrentPrincipal, db: DbDep) -> ScreeningOut:
    s = service.record_screening(db, actor, application_id, questions=[q.model_dump() for q in body.questions],
                                 rating=body.rating, outcome=body.outcome, notes=body.notes)
    return ScreeningOut(id=s.id, recruiter_name=actor.full_name, questions=s.questions, rating=s.rating,
                        outcome=s.outcome, notes=s.notes, created_at=s.created_at)


# --- approvals -------------------------------------------------------------------------------
class ShortlistIn(BaseModel):
    note: str | None = Field(None, max_length=1000)


@router.post("/applications/{application_id}/shortlist", response_model=ApprovalOut)
def shortlist(application_id: uuid.UUID, body: ShortlistIn, actor: CurrentPrincipal, db: DbDep) -> ApprovalOut:
    r = service.shortlist(db, actor, application_id, body.note)
    return _approval_out(r, user_names(db, {x for x in (r.requested_by, r.decided_by) if x}))


class InboxOut(BaseModel):
    approval: ApprovalOut
    application_id: uuid.UUID
    candidate_id: uuid.UUID
    candidate_name: str
    requirement_id: uuid.UUID
    requirement_title: str
    stage_name: str
    match_score: Decimal | None
    detail: dict[str, Any]


@router.get("/approvals", response_model=list[InboxOut])
def approvals(principal: CurrentPrincipal, db: DbDep) -> list[InboxOut]:
    items = service.inbox(db, principal)
    names = user_names(db, {i.request.requested_by for i in items if i.request.requested_by})
    return [InboxOut(approval=_approval_out(i.request, names), application_id=i.app.id, candidate_id=i.candidate.id,
                     candidate_name=i.candidate.full_name, requirement_id=i.requirement.id,
                     requirement_title=i.requirement.title, stage_name=i.app.stage.name,
                     match_score=i.app.match_score, detail=i.detail) for i in items]


class ApprovalDecisionIn(BaseModel):
    approve: bool
    note: str | None = Field(None, max_length=1000)


@router.post("/approvals/{request_id}/decide", response_model=ApprovalOut)
def decide(request_id: uuid.UUID, body: ApprovalDecisionIn, actor: CurrentPrincipal, db: DbDep, storage: StorageDep,
           transport: TransportDep) -> ApprovalOut:
    r = service.decide(db, actor, request_id, approve=body.approve, note=body.note, storage=storage,
                       transport=transport)
    return _approval_out(r, user_names(db, {x for x in (r.requested_by, r.decided_by) if x}))


@router.post("/approvals/{request_id}/withdraw", response_model=ApprovalOut)
def withdraw(request_id: uuid.UUID, actor: CurrentPrincipal, db: DbDep) -> ApprovalOut:
    r = service.withdraw(db, actor, request_id)
    return _approval_out(r, user_names(db, {r.requested_by} if r.requested_by else set()))


# --- submissions -----------------------------------------------------------------------------
class ContactChoiceOut(BaseModel):
    id: uuid.UUID
    name: str
    email: str | None
    designation: str | None


class ResumeChoiceOut(BaseModel):
    id: uuid.UUID
    version: int
    is_current: bool
    created_at: datetime


class SubmissionPrepOut(BaseModel):
    summary: str
    contacts: list[ContactChoiceOut]
    resumes: list[ResumeChoiceOut]


@router.get("/applications/{application_id}/submission-prep", response_model=SubmissionPrepOut)
def submission_prep(application_id: uuid.UUID, principal: CurrentPrincipal, db: DbDep) -> SubmissionPrepOut:
    v = service.overview(db, principal, application_id)
    contacts = db.scalars(select(ClientContact).where(ClientContact.client_id == v.requirement.client_id,
                                                      ClientContact.is_active.is_(True))
                          .order_by(ClientContact.is_primary.desc(), ClientContact.name))
    resumes = db.scalars(select(CandidateResume).where(CandidateResume.candidate_id == v.candidate.id)
                         .order_by(CandidateResume.version.desc()))
    return SubmissionPrepOut(
        summary=service.default_summary(db, v.app),
        contacts=[ContactChoiceOut(id=c.id, name=c.name, email=c.email, designation=c.designation) for c in contacts],
        resumes=[ResumeChoiceOut(id=r.id, version=r.version, is_current=r.is_current, created_at=r.created_at)
                 for r in resumes])


class SubmissionIn(BaseModel):
    contact_id: uuid.UUID | None = None
    resume_id: uuid.UUID | None = None
    summary: str | None = Field(None, max_length=5000)
    include_ctc: bool = False
    delivery: Literal["email", "manual"] = "email"


@router.post("/applications/{application_id}/submissions", response_model=SubmissionOut, status_code=201)
def create_submission(application_id: uuid.UUID, body: SubmissionIn, actor: CurrentPrincipal,
                      db: DbDep) -> SubmissionOut:
    return _sub_out(db, service.create_submission(db, actor, application_id, contact_id=body.contact_id,
                                                  resume_id=body.resume_id, summary=body.summary,
                                                  include_ctc=body.include_ctc, delivery=body.delivery))


class SubmissionEditIn(BaseModel):
    summary: str = Field(min_length=1, max_length=5000)
    include_ctc: bool = False


@router.patch("/submissions/{submission_id}", response_model=SubmissionOut)
def update_submission(submission_id: uuid.UUID, body: SubmissionEditIn, actor: CurrentPrincipal,
                      db: DbDep) -> SubmissionOut:
    return _sub_out(db, service.update_submission(db, actor, submission_id, summary=body.summary,
                                                  include_ctc=body.include_ctc))


@router.post("/submissions/{submission_id}/submit", response_model=SubmissionOut)
def submit_submission(submission_id: uuid.UUID, actor: CurrentPrincipal, db: DbDep, storage: StorageDep,
                      transport: TransportDep) -> SubmissionOut:
    return _sub_out(db, service.submit(db, actor, submission_id, storage=storage, transport=transport))


@router.post("/submissions/{submission_id}/send", response_model=SubmissionOut)
def send_submission(submission_id: uuid.UUID, actor: Annotated[Principal, Depends(require_permission(
        "submission.approve"))], db: DbDep, storage: StorageDep, transport: TransportDep) -> SubmissionOut:
    return _sub_out(db, service.send_submission(db, actor, submission_id, storage=storage, transport=transport))


class ClientFeedbackIn(BaseModel):
    outcome: Literal["shortlisted", "rejected", "on_hold"]
    feedback: str | None = Field(None, max_length=3000)


@router.post("/submissions/{submission_id}/feedback", response_model=SubmissionOut)
def client_feedback(submission_id: uuid.UUID, body: ClientFeedbackIn, actor: CurrentPrincipal,
                    db: DbDep) -> SubmissionOut:
    return _sub_out(db, service.client_feedback(db, actor, submission_id, outcome=body.outcome,
                                                feedback=body.feedback))


# --- interviews ------------------------------------------------------------------------------
class InterviewerIn(BaseModel):
    user_id: uuid.UUID | None = None
    name: str | None = Field(None, max_length=200)
    email: str | None = Field(None, max_length=254)


class InterviewIn(BaseModel):
    round_type: Literal["technical", "managerial", "hr", "client"]
    mode: Literal["video", "in_person", "phone"]
    starts_at: datetime
    duration_minutes: int = Field(60, ge=15, le=480)
    location: str | None = Field(None, max_length=500)
    interviewers: list[InterviewerIn] = Field(default_factory=list, max_length=10)
    notes: str | None = Field(None, max_length=3000)
    send_invite: bool = True

    _tz = field_validator("starts_at")(_aware)


class InviteOut(BaseModel):
    sent: bool
    message: str | None


class ScheduledOut(BaseModel):
    interview: InterviewOut
    invite: InviteOut | None


def _interviewers(db: DbDep, items: list[InterviewerIn]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i in items:
        if i.user_id:
            u = db.get(User, i.user_id)
            if u is None:
                continue
            out.append({"user_id": str(u.id), "name": u.full_name, "email": u.email})
        elif i.name:
            out.append({"name": i.name, "email": i.email})
    return out


def _scheduled(iv: Interview, inv: service.InviteResult | None) -> ScheduledOut:
    invite = InviteOut(sent=inv.sent, message=inv.message) if inv else None
    return ScheduledOut(interview=_iv_out(iv, []), invite=invite)


@router.post("/applications/{application_id}/interviews", response_model=ScheduledOut, status_code=201)
def schedule(application_id: uuid.UUID, body: InterviewIn, actor: CurrentPrincipal, db: DbDep,
             transport: TransportDep) -> ScheduledOut:
    iv, inv = service.schedule_interview(db, actor, transport, application_id, round_type=body.round_type,
                                         mode=body.mode, starts_at=body.starts_at,
                                         duration_minutes=body.duration_minutes, location=body.location,
                                         interviewers=_interviewers(db, body.interviewers), notes=body.notes,
                                         send_invite=body.send_invite)
    return _scheduled(iv, inv)


class RescheduleIn(BaseModel):
    starts_at: datetime
    duration_minutes: int = Field(60, ge=15, le=480)
    location: str | None = Field(None, max_length=500)
    send_invite: bool = True

    _tz = field_validator("starts_at")(_aware)


@router.patch("/interviews/{interview_id}", response_model=ScheduledOut)
def reschedule(interview_id: uuid.UUID, body: RescheduleIn, actor: CurrentPrincipal, db: DbDep,
               transport: TransportDep) -> ScheduledOut:
    iv, inv = service.reschedule(db, actor, transport, interview_id, starts_at=body.starts_at,
                                 duration_minutes=body.duration_minutes, location=body.location,
                                 send_invite=body.send_invite)
    return _scheduled(iv, inv)


class CancelIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    notify: bool = True


@router.post("/interviews/{interview_id}/cancel", response_model=ScheduledOut)
def cancel_interview(interview_id: uuid.UUID, body: CancelIn, actor: CurrentPrincipal, db: DbDep,
                     transport: TransportDep) -> ScheduledOut:
    iv, inv = service.cancel_interview(db, actor, transport, interview_id, reason=body.reason, notify=body.notify)
    return _scheduled(iv, inv)


@router.post("/interviews/{interview_id}/no-show", response_model=InterviewOut)
def no_show(interview_id: uuid.UUID, actor: CurrentPrincipal, db: DbDep) -> InterviewOut:
    return _iv_out(service.no_show(db, actor, interview_id), [])


class FeedbackIn(BaseModel):
    interviewer_user_id: uuid.UUID | None = None
    interviewer_name: str | None = Field(None, max_length=200)
    ratings: dict[str, int] = Field(default_factory=dict, max_length=10)
    recommendation: Literal["hire", "no_hire", "hold"]
    comments: str | None = Field(None, max_length=5000)

    @field_validator("ratings")
    @classmethod
    def _range(cls, v: dict[str, int]) -> dict[str, int]:
        if any(not 1 <= x <= 5 for x in v.values()) or any(len(k) > 40 for k in v):
            raise ValueError("ratings are 1 to 5 with short names")
        return v


@router.post("/interviews/{interview_id}/feedback", response_model=FeedbackOut, status_code=201)
def feedback(interview_id: uuid.UUID, body: FeedbackIn, actor: CurrentPrincipal, db: DbDep) -> FeedbackOut:
    return _fb_out(service.record_feedback(db, actor, interview_id, interviewer_user_id=body.interviewer_user_id,
                                           interviewer_name=body.interviewer_name, ratings=body.ratings,
                                           recommendation=body.recommendation, comments=body.comments))


class UpcomingOut(BaseModel):
    interview: InterviewOut
    application_id: uuid.UUID
    candidate_id: uuid.UUID
    candidate_name: str
    requirement_id: uuid.UUID
    requirement_title: str


@router.get("/interviews/upcoming", response_model=list[UpcomingOut])
def upcoming(principal: CurrentPrincipal, db: DbDep) -> list[UpcomingOut]:
    from app.modules.requirements.models import JobRequirement
    from app.modules.talent.models import Candidate

    out = []
    for iv, app in service.upcoming_interviews(db, principal):
        c, r = db.get(Candidate, app.candidate_id), db.get(JobRequirement, app.requirement_id)
        if c and r:
            out.append(UpcomingOut(interview=_iv_out(iv, []), application_id=app.id, candidate_id=c.id,
                                   candidate_name=c.full_name, requirement_id=r.id, requirement_title=r.title))
    return out


# --- offers ----------------------------------------------------------------------------------
class OfferIn(BaseModel):
    designation: str = Field(min_length=1, max_length=200)
    offered_ctc_lakh: Decimal = Field(gt=0, le=1000)
    joining_date: date | None = None
    notes: str | None = Field(None, max_length=3000)


def _offer_resp(db: DbDep, principal: Principal, o: Offer) -> OfferOut:
    j = db.scalar(select(JoiningRecord).where(JoiningRecord.offer_id == o.id))
    return _offer_out(o, j, service.overview(db, principal, o.application_id).can_see_ctc)


@router.post("/applications/{application_id}/offers", response_model=OfferOut, status_code=201)
def create_offer(application_id: uuid.UUID, body: OfferIn, actor: CurrentPrincipal, db: DbDep) -> OfferOut:
    o = service.create_offer(db, actor, application_id, designation=body.designation,
                             offered_ctc=body.offered_ctc_lakh * service.LAKH, joining_date=body.joining_date,
                             notes=body.notes)
    return _offer_resp(db, actor, o)


@router.patch("/offers/{offer_id}", response_model=OfferOut)
def update_offer(offer_id: uuid.UUID, body: OfferIn, actor: CurrentPrincipal, db: DbDep) -> OfferOut:
    o = service.update_offer(db, actor, offer_id, designation=body.designation,
                             offered_ctc=body.offered_ctc_lakh * service.LAKH, joining_date=body.joining_date,
                             notes=body.notes)
    return _offer_resp(db, actor, o)


@router.post("/offers/{offer_id}/submit", response_model=OfferOut)
def submit_offer(offer_id: uuid.UUID, actor: CurrentPrincipal, db: DbDep) -> OfferOut:
    return _offer_resp(db, actor, service.submit_offer(db, actor, offer_id))


@router.post("/offers/{offer_id}/release", response_model=OfferOut)
def release_offer(offer_id: uuid.UUID, actor: CurrentPrincipal, db: DbDep) -> OfferOut:
    return _offer_resp(db, actor, service.release_offer(db, actor, offer_id))


class OfferResponseIn(BaseModel):
    accepted: bool
    reason: str | None = Field(None, max_length=500)
    joining_date: date | None = None


@router.post("/offers/{offer_id}/response", response_model=OfferOut)
def offer_response(offer_id: uuid.UUID, body: OfferResponseIn, actor: CurrentPrincipal, db: DbDep) -> OfferOut:
    return _offer_resp(db, actor, service.offer_response(db, actor, offer_id, accepted=body.accepted,
                                                         reason=body.reason, joining_date=body.joining_date))


class ReasonIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


@router.post("/offers/{offer_id}/revoke", response_model=OfferOut)
def revoke_offer(offer_id: uuid.UUID, body: ReasonIn, actor: CurrentPrincipal, db: DbDep) -> OfferOut:
    return _offer_resp(db, actor, service.revoke_offer(db, actor, offer_id, body.reason))


class JoiningIn(BaseModel):
    status: Literal["awaiting", "deferred", "joined", "no_show"]
    expected_on: date | None = None
    joined_on: date | None = None
    note: str | None = Field(None, max_length=500)


@router.patch("/joining/{joining_id}", response_model=JoiningOut)
def update_joining(joining_id: uuid.UUID, body: JoiningIn, actor: CurrentPrincipal, db: DbDep) -> JoiningOut:
    j = service.update_joining(db, actor, joining_id, status=body.status, expected_on=body.expected_on,
                               joined_on=body.joined_on, note=body.note)
    return JoiningOut(id=j.id, status=j.status, expected_on=j.expected_on, joined_on=j.joined_on, note=j.note)


# --- board -----------------------------------------------------------------------------------
class BulkStageIn(BaseModel):
    application_ids: list[uuid.UUID] = Field(min_length=1, max_length=service.BULK_LIMIT)
    stage: str = Field(min_length=1, max_length=40)
    reason: str | None = Field(None, max_length=500)


@router.post("/requirements/{requirement_id}/applications/bulk-stage", response_model=dict[str, str])
def bulk_stage(requirement_id: uuid.UUID, body: BulkStageIn, actor: CurrentPrincipal, db: DbDep) -> dict[str, str]:
    return service.bulk_move(db, actor, requirement_id, body.application_ids, body.stage, body.reason)


class BulkMessageIn(BaseModel):
    application_ids: list[uuid.UUID] = Field(min_length=1, max_length=service.BULK_LIMIT)
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=10_000)
    template_id: uuid.UUID | None = None
    purpose: Literal["outreach", "screening_invite", "follow_up", "update", "other"] = "outreach"


class BulkMessageOut(BaseModel):
    batch_id: uuid.UUID
    results: dict[str, str]


@router.post("/requirements/{requirement_id}/bulk-message", response_model=BulkMessageOut)
def bulk_message(requirement_id: uuid.UUID, body: BulkMessageIn, actor: CurrentPrincipal, db: DbDep) -> BulkMessageOut:
    batch, results = service.bulk_message(db, actor, requirement_id, body.application_ids, subject=body.subject,
                                          body=body.body, template_id=body.template_id, purpose=body.purpose)
    return BulkMessageOut(batch_id=batch, results=results)


class BatchApprovalOut(BaseModel):
    approved: int
    skipped: dict[str, str]


@router.post("/communications/batches/{batch_id}/approve", response_model=BatchApprovalOut)
def approve_batch(batch_id: uuid.UUID, actor: CanApproveMessages, db: DbDep, transport: TransportDep) -> \
        BatchApprovalOut:
    approved, skipped = comms.approve_batch(db, actor, batch_id)
    for cid in approved:
        comms.deliver_due(db, transport, only=cid)
    return BatchApprovalOut(approved=len(approved), skipped=skipped)


class InterviewerOptionOut(BaseModel):
    id: uuid.UUID
    full_name: str


@router.get("/interviewers", response_model=list[InterviewerOptionOut])
def interviewer_options(_: Annotated[Principal, Depends(require_permission("interview.manage"))],
                        db: DbDep) -> list[InterviewerOptionOut]:
    """Active colleagues who can be named as interviewers (names only)."""
    users = db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.full_name))
    return [InterviewerOptionOut(id=u.id, full_name=u.full_name) for u in users]
