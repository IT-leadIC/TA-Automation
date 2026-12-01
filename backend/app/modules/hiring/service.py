"""Hiring steps on an application (specification sections 9-12).

Approval rule (ADR-021): a step that needs approval goes to the approval inbox when the person doing
it lacks the approving permission; a holder of that permission acts directly, recorded as the
approver. Nobody decides a request they raised. The AI never rejects, submits, records an evaluation
or releases an offer: those are human actions here.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import utcnow
from app.core.errors import AppError, Conflict, NotFound, PermissionDenied, Unprocessable
from app.modules.ai import service as ai
from app.modules.ai.outputs import ScreeningQuestions
from app.modules.ai.providers import AIProvider
from app.modules.ai.redact import Redacted
from app.modules.clients.models import ClientContact
from app.modules.comms import service as comms
from app.modules.comms.transport import Outgoing, Transport, TransportError, build_email
from app.modules.files import service as files
from app.modules.files.models import StoredFile
from app.modules.files.storage import Storage
from app.modules.hiring.models import (
    ApprovalRequest,
    ClientSubmission,
    Interview,
    InterviewFeedback,
    JoiningRecord,
    Offer,
    Screening,
)
from app.modules.identity.models import User
from app.modules.identity.principal import Principal
from app.modules.notifications import service as notices
from app.modules.pipeline import service as pipeline
from app.modules.pipeline.models import CandidateApplication
from app.modules.pipeline.stages import CLOSED_CATEGORIES
from app.modules.requirements.models import JobRequirement
from app.modules.talent.models import Candidate, CandidateResume
from app.modules.talent.privacy import access_for

APPROVER = {"shortlist": "shortlist.approve", "client_submission": "submission.approve", "offer": "offer.approve"}
OPEN_OFFER = ("draft", "pending_approval", "approved", "released")
LAKH = Decimal(100_000)


def _app(db: DbSession, actor: Principal, application_id: uuid.UUID, *, for_update: bool = False,
         open_only: bool = True) -> CandidateApplication:
    app = pipeline.visible_application(db, actor, application_id, for_update)
    if open_only and app.stage.category in CLOSED_CATEGORIES:
        raise Conflict("This application is closed. Reopen it by moving it to an active stage first.")
    return app


def _need(actor: Principal, code: str) -> None:
    if not actor.can(code):
        raise PermissionDenied()


def _candidate(db: DbSession, app: CandidateApplication) -> Candidate:
    c = db.get(Candidate, app.candidate_id)
    if c is None:
        raise NotFound("Candidate not found.")
    return c


def _requirement(db: DbSession, app: CandidateApplication) -> JobRequirement:
    r = db.get(JobRequirement, app.requirement_id)
    if r is None:
        raise NotFound("Requirement not found.")
    return r


KIND_LABEL = {"shortlist": "Shortlist", "client_submission": "Client submission", "offer": "Offer"}


def _tell(db: DbSession, type_: str, app: CandidateApplication, people: Any, headline: str, *, key: str,
          body: str | None = None, exclude: uuid.UUID | None = None, link: str | None = None) -> None:
    """Notify people about this application (no commit; rides the caller's transaction)."""
    c, req = _candidate(db, app), _requirement(db, app)
    notices.notify(db, type_, people, title=f"{headline}: {c.full_name} for {req.title}", body=body,
                   link=link or notices.app_link(req.id, app.id), key=key, exclude=exclude)


def _audit(db: DbSession, actor: Principal, action: str, app: CandidateApplication, **after: Any) -> None:
    audit.record(db, action, actor_id=actor.user_id, entity_type="application", entity_id=app.id,
                 after={k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in after.items()}, ip=actor.ip)


# --- screening -------------------------------------------------------------------------------
def suggest_questions(db: DbSession, provider: AIProvider, actor: Principal, application_id: uuid.UUID) -> list[str]:
    """Questions from the requirement only: no candidate data is sent to the AI."""
    app = _app(db, actor, application_id)
    req = _requirement(db, app)
    from app.modules.requirements.service import domain_names

    names = domain_names(db, {d for d in (req.domain_id, req.subdomain_id) if d})
    facts = {"title": req.title,
             "mandatory_skills": [s.skill.name for s in req.skills if s.importance == "mandatory"],
             "preferred_skills": [s.skill.name for s in req.skills if s.importance == "preferred"],
             "domain": names.get(req.subdomain_id) if req.subdomain_id else names.get(req.domain_id)
             if req.domain_id else None,
             "experience_years": [float(x) if x is not None else None for x in (req.exp_min, req.exp_max)],
             "locations": req.locations, "work_mode": req.work_mode}
    out = ai.run_task(db, provider, task="screening.questions", document=Redacted(json.dumps(facts), {}),
                      output_model=ScreeningQuestions, entity_type="requirement", entity_id=req.id,
                      related_id=app.id, actor_id=actor.user_id).output
    if not isinstance(out, ScreeningQuestions):  # pragma: no cover - validated by run_task
        raise AppError("The AI returned an unexpected result.")
    return [q.strip() for q in out.questions if q.strip()][:15]


def record_screening(db: DbSession, actor: Principal, application_id: uuid.UUID, *, questions: list[dict[str, str]],
                     rating: int, outcome: str, notes: str | None) -> Screening:
    _need(actor, "application.manage")
    app = _app(db, actor, application_id, for_update=True)
    if outcome != "proceed" and not (notes or "").strip():
        raise Unprocessable("Add a note explaining the outcome.")
    s = Screening(application_id=app.id, recruiter_id=actor.user_id, questions=questions, rating=rating,
                  outcome=outcome, notes=notes)
    db.add(s)
    target = {"proceed": "initial_screening", "hold": "on_hold", "not_proceed": "not_selected"}[outcome]
    pipeline.transition(db, actor, app, target, f"Screening: {notes}" if notes else "Screening done", workflow=True)
    _audit(db, actor, "screening.recorded", app, outcome=outcome, rating=rating)
    db.commit()
    return s


# --- approvals -------------------------------------------------------------------------------
def _request(db: DbSession, actor: Principal, kind: str, app: CandidateApplication, entity_id: uuid.UUID | None,
             note: str | None) -> ApprovalRequest:
    if db.scalar(select(ApprovalRequest.id).where(ApprovalRequest.application_id == app.id,
                                                  ApprovalRequest.kind == kind, ApprovalRequest.status == "pending",
                                                  ApprovalRequest.entity_id == entity_id if entity_id else
                                                  ApprovalRequest.entity_id.is_(None))):
        raise Conflict("An approval request is already waiting.")
    r = ApprovalRequest(kind=kind, application_id=app.id, entity_id=entity_id, note=note, requested_by=actor.user_id)
    db.add(r)
    db.flush()
    _tell(db, "approval", app, notices.users_with(db, APPROVER[kind]), f"{KIND_LABEL[kind]} needs your approval",
          key=f"approval:{r.id}", body=f"Requested by {actor.full_name}." + (f" “{note}”" if note else ""),
          exclude=actor.user_id, link="/approvals")
    return r


def _self_approved(db: DbSession, actor: Principal, kind: str, app: CandidateApplication,
                   entity_id: uuid.UUID | None, note: str | None) -> ApprovalRequest:
    """A holder of the approving permission acts directly; the decision is still recorded."""
    now = utcnow()
    r = ApprovalRequest(kind=kind, application_id=app.id, entity_id=entity_id, note=note, requested_by=actor.user_id,
                        status="approved", decided_by=actor.user_id, decided_at=now,
                        decision_note="Approved by the person with approval rights who did the step")
    db.add(r)
    db.flush()
    return r


def shortlist(db: DbSession, actor: Principal, application_id: uuid.UUID, note: str | None) -> ApprovalRequest:
    _need(actor, "application.manage")
    app = _app(db, actor, application_id, for_update=True)
    if shortlist_status(db, app.id) == "approved":
        raise Conflict("This candidate is already approved for submission.")
    if actor.can("shortlist.approve"):
        r = _self_approved(db, actor, "shortlist", app, None, note)
        pipeline.transition(db, actor, app, "manager_approval", "Shortlist approved", workflow=True)
    else:
        r = _request(db, actor, "shortlist", app, None, note)
        pipeline.transition(db, actor, app, "manager_approval", "Shortlist sent for approval", workflow=True)
    _audit(db, actor, "shortlist.requested", app, status=r.status)
    db.commit()
    return r


def shortlist_status(db: DbSession, application_id: uuid.UUID) -> str | None:
    return db.scalar(select(ApprovalRequest.status).where(ApprovalRequest.application_id == application_id,
                                                          ApprovalRequest.kind == "shortlist")
                     .order_by(ApprovalRequest.created_at.desc()).limit(1))


@dataclass(frozen=True)
class InboxItem:
    request: ApprovalRequest
    app: CandidateApplication
    candidate: Candidate
    requirement: JobRequirement
    detail: dict[str, Any]


def inbox(db: DbSession, principal: Principal) -> list[InboxItem]:
    kinds = [k for k, perm in APPROVER.items() if principal.can(perm)]
    if not kinds:
        return []
    out = []
    for r in db.scalars(select(ApprovalRequest).where(ApprovalRequest.status == "pending",
                                                      ApprovalRequest.kind.in_(kinds))
                        .order_by(ApprovalRequest.created_at)):
        app = db.get(CandidateApplication, r.application_id)
        if app is None:
            continue
        c, req = _candidate(db, app), _requirement(db, app)
        detail: dict[str, Any] = {}
        if r.kind == "client_submission" and r.entity_id:
            sub = db.get(ClientSubmission, r.entity_id)
            if sub is not None:
                contact = db.get(ClientContact, sub.client_contact_id) if sub.client_contact_id else None
                detail = {"summary": sub.profile_summary, "delivery": sub.delivery, "include_ctc": sub.include_ctc,
                          "contact": contact.name if contact else None}
        elif r.kind == "offer" and r.entity_id:
            offer = db.get(Offer, r.entity_id)
            if offer is not None:
                detail = {"designation": offer.designation, "offered_ctc": str(offer.offered_ctc),
                          "expected_ctc": str(offer.expected_ctc) if offer.expected_ctc is not None else None,
                          "joining_date": offer.joining_date.isoformat() if offer.joining_date else None}
        out.append(InboxItem(r, app, c, req, detail))
    return out


def decide(db: DbSession, approver: Principal, request_id: uuid.UUID, *, approve: bool, note: str | None,
           storage: Storage, transport: Transport) -> ApprovalRequest:
    r = db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == request_id).with_for_update())
    if r is None or r.status != "pending":
        raise NotFound("No request is waiting with this reference.")
    _need(approver, APPROVER[r.kind])
    if r.requested_by == approver.user_id:
        raise PermissionDenied("Another person must decide your request.")
    if not approve and not (note or "").strip():
        raise Unprocessable("Say why, so the requester can act on it.")
    app = pipeline.visible_application(db, approver, r.application_id, for_update=True)
    r.status, r.decided_by, r.decided_at, r.decision_note = ("approved" if approve else "rejected", approver.user_id,
                                                             utcnow(), note)
    if r.kind == "shortlist" and not approve:
        pipeline.transition(db, approver, app, "recruiter_review", f"Shortlist returned: {note}", workflow=True)
    elif r.kind == "client_submission" and r.entity_id:
        sub = db.get(ClientSubmission, r.entity_id)
        if sub is None:
            raise NotFound("Submission not found.")
        if approve:
            sub.status = "approved"
        else:
            sub.status = "draft"
    elif r.kind == "offer" and r.entity_id:
        offer = db.get(Offer, r.entity_id)
        if offer is None:
            raise NotFound("Offer not found.")
        offer.status = "approved" if approve else "draft"
        if approve:
            offer.approved_by, offer.approved_at = approver.user_id, utcnow()
    _tell(db, "approval", app, [r.requested_by], f"{KIND_LABEL[r.kind]} {'approved' if approve else 'returned'}",
          key=f"approval.decided:{r.id}", body=f"By {approver.full_name}." + (f" “{note}”" if note else ""),
          exclude=approver.user_id)
    _audit(db, approver, f"{r.kind}.{'approved' if approve else 'returned'}", app, request_id=r.id)
    db.commit()
    if r.kind == "client_submission" and approve and r.entity_id:
        send_submission(db, approver, r.entity_id, storage=storage, transport=transport)
    return r


def withdraw(db: DbSession, actor: Principal, request_id: uuid.UUID) -> ApprovalRequest:
    r = db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == request_id).with_for_update())
    if r is None or r.status != "pending" or r.requested_by != actor.user_id:
        raise NotFound("No request of yours is waiting with this reference.")
    r.status, r.decided_at = "withdrawn", utcnow()
    if r.kind == "client_submission" and r.entity_id and (sub := db.get(ClientSubmission, r.entity_id)):
        sub.status = "draft"
    if r.kind == "offer" and r.entity_id and (offer := db.get(Offer, r.entity_id)):
        offer.status = "draft"
    db.commit()
    return r


# --- client submissions ----------------------------------------------------------------------
def default_summary(db: DbSession, app: CandidateApplication) -> str:
    """A factual profile summary without contact details (the client contacts the candidate via LeadIC)."""
    c = _candidate(db, app)
    lines = [f"Candidate: {c.full_name}"]
    if c.current_title or c.current_employer:
        lines.append(f"Current role: {', '.join(x for x in (c.current_title, c.current_employer) if x)}")
    if c.total_exp_years is not None:
        rel = f" ({c.relevant_exp_years:g} in VLSI)" if c.relevant_exp_years is not None else ""
        lines.append(f"Experience: {c.total_exp_years:g} years{rel}")
    if c.skills:
        lines.append("Key skills: " + ", ".join(s.skill.name for s in c.skills[:12]))
    if c.current_location:
        lines.append(f"Location: {c.current_location}")
    if c.notice_days is not None:
        lines.append(f"Notice period: {c.notice_days} days")
    return "\n".join(lines)


def create_submission(db: DbSession, actor: Principal, application_id: uuid.UUID, *, contact_id: uuid.UUID | None,
                      resume_id: uuid.UUID | None, summary: str | None, include_ctc: bool,
                      delivery: str) -> ClientSubmission:
    _need(actor, "submission.prepare")
    app = _app(db, actor, application_id, for_update=True)
    if shortlist_status(db, app.id) != "approved":
        raise Conflict("The shortlist must be approved before the profile goes to the client.")
    if db.scalar(select(ClientSubmission.id).where(ClientSubmission.application_id == app.id,
                                                   ClientSubmission.status.in_(("draft", "pending_approval",
                                                                                "approved", "submitted",
                                                                                "shortlisted", "on_hold")))):
        raise Conflict("This candidate already has an open submission for this requirement.")
    req, c = _requirement(db, app), _candidate(db, app)
    if contact_id is not None:
        contact = db.get(ClientContact, contact_id)
        if contact is None or contact.client_id != req.client_id or not contact.is_active:
            raise Unprocessable("Choose a contact of this requirement's client.")
    if delivery == "email" and (contact_id is None or not db.get(ClientContact, contact_id).email):  # type: ignore[union-attr]
        raise Unprocessable("Choose a client contact with an email address, or record a portal submission.")
    if resume_id is None:
        resume_id = db.scalar(select(CandidateResume.id).where(CandidateResume.candidate_id == c.id,
                                                               CandidateResume.is_current.is_(True)))
    elif db.scalar(select(CandidateResume.candidate_id).where(CandidateResume.id == resume_id)) != c.id:
        raise Unprocessable("That resume belongs to another candidate.")
    if include_ctc and not access_for(db, actor, [c])[c.id].compensation:
        raise PermissionDenied("You cannot see this candidate's CTC, so it cannot be included.")
    sub = ClientSubmission(application_id=app.id, client_contact_id=contact_id, resume_id=resume_id,
                           profile_summary=(summary or default_summary(db, app)).strip(), include_ctc=include_ctc,
                           delivery=delivery, created_by=actor.user_id)
    db.add(sub)
    db.flush()
    _audit(db, actor, "submission.drafted", app, submission_id=sub.id, delivery=delivery)
    db.commit()
    return sub


def _submission(db: DbSession, actor: Principal, submission_id: uuid.UUID) -> tuple[ClientSubmission,
                                                                                   CandidateApplication]:
    sub = db.scalar(select(ClientSubmission).where(ClientSubmission.id == submission_id).with_for_update())
    if sub is None:
        raise NotFound("Submission not found.")
    return sub, pipeline.visible_application(db, actor, sub.application_id, for_update=True)


def update_submission(db: DbSession, actor: Principal, submission_id: uuid.UUID, *, summary: str,
                      include_ctc: bool) -> ClientSubmission:
    _need(actor, "submission.prepare")
    sub, app = _submission(db, actor, submission_id)
    if sub.status != "draft":
        raise Conflict("Only a draft submission can be changed.")
    c = _candidate(db, app)
    if include_ctc and not access_for(db, actor, [c])[c.id].compensation:
        raise PermissionDenied("You cannot see this candidate's CTC, so it cannot be included.")
    sub.profile_summary, sub.include_ctc = summary.strip(), include_ctc
    db.commit()
    return sub


def submit(db: DbSession, actor: Principal, submission_id: uuid.UUID, *, storage: Storage,
           transport: Transport) -> ClientSubmission:
    _need(actor, "submission.prepare")
    sub, app = _submission(db, actor, submission_id)
    if sub.status != "draft":
        raise Conflict("This submission has already been sent for approval or submitted.")
    if actor.can("submission.approve"):
        _self_approved(db, actor, "client_submission", app, sub.id, None)
        sub.status = "approved"
        db.commit()
        return send_submission(db, actor, sub.id, storage=storage, transport=transport)
    _request(db, actor, "client_submission", app, sub.id, None)
    sub.status = "pending_approval"
    _audit(db, actor, "submission.submitted_for_approval", app, submission_id=sub.id)
    db.commit()
    return sub


def _ctc_lines(c: Candidate) -> list[str]:
    out = []
    if c.current_ctc is not None:
        out.append(f"Current CTC: Rs {c.current_ctc / LAKH:.1f} lakh per year")
    if c.expected_ctc is not None:
        out.append(f"Expected CTC: Rs {c.expected_ctc / LAKH:.1f} lakh per year")
    return out


def send_submission(db: DbSession, actor: Principal, submission_id: uuid.UUID, *, storage: Storage,
                    transport: Transport) -> ClientSubmission:
    """Send an approved submission: email to the client contact with the resume, or record a portal upload."""
    sub, app = _submission(db, actor, submission_id)
    if sub.status != "approved":
        raise Conflict("Only an approved submission can be sent.")
    c, req = _candidate(db, app), _requirement(db, app)
    if comms.consent_withdrawn(db, c.id, "any"):
        raise Conflict("The candidate withdrew consent for recruitment; the profile cannot be shared.")
    if sub.delivery == "email":
        contact = db.get(ClientContact, sub.client_contact_id) if sub.client_contact_id else None
        if contact is None or not contact.email:
            raise Conflict("The client contact has no email address.")
        sender = comms.sender_for(db, actor.user_id)
        body = [f"Dear {contact.name},", "",
                f"Please find a profile for {req.title} ({req.code}).", "", sub.profile_summary]
        if sub.include_ctc:
            body += ["", *_ctc_lines(c)]
        body += ["", "Please share your feedback, and contact me to arrange interviews.", "", "Regards,",
                 sender.from_name.replace(" (LeadIC Design)", ""), "LeadIC Design"]
        domain = sender.account.email.rpartition("@")[2] or "localhost"
        from email.utils import make_msgid

        msg = build_email(Outgoing(from_email=sender.account.email, from_name=sender.from_name, to=contact.email,
                                   subject=f"Profile for {req.title}: {c.full_name}", text="\n".join(body),
                                   message_id=make_msgid(domain=domain), reply_to=sender.reply_to))
        if sub.resume_id is not None:
            resume = db.get(CandidateResume, sub.resume_id)
            stored = db.get(StoredFile, resume.file_id) if resume else None
            if stored is not None:
                data = files.read_for_download(storage, stored)
                main, _, subtype = stored.media_type.partition("/")
                msg.add_attachment(data, maintype=main, subtype=subtype,
                                   filename=f"{c.full_name.replace(' ', '_')}_resume{_ext(stored.original_name)}")
        try:
            transport.send(sender.account, msg)
        except TransportError as exc:
            raise Conflict(f"Approved, but the email could not be sent: {exc} Try sending again.") from exc
        sub.message_id = msg["Message-ID"]
    sub.status, sub.submitted_at, sub.submitted_by = "submitted", utcnow(), actor.user_id
    pipeline.transition(db, actor, app, "client_submitted",
                        "Sent to the client" if sub.delivery == "email" else "Submitted on the client's portal",
                        workflow=True)
    _audit(db, actor, "submission.sent", app, submission_id=sub.id, delivery=sub.delivery)
    db.commit()
    return sub


def _ext(name: str) -> str:
    return name[name.rfind("."):] if "." in name else ""


def client_feedback(db: DbSession, actor: Principal, submission_id: uuid.UUID, *, outcome: str,
                    feedback: str | None) -> ClientSubmission:
    _need(actor, "application.manage")
    sub, app = _submission(db, actor, submission_id)
    if sub.status not in ("submitted", "on_hold", "shortlisted"):
        raise Conflict("Feedback can be recorded only for a submitted profile.")
    if outcome == "rejected" and not (feedback or "").strip():
        raise Unprocessable("Record the client's reason.")
    sub.status, sub.client_feedback, sub.feedback_at = outcome, feedback, utcnow()
    target = {"shortlisted": "client_shortlisted", "rejected": "not_selected", "on_hold": "on_hold"}[outcome]
    pipeline.transition(db, actor, app, target, f"Client: {feedback}" if feedback else "Client feedback",
                        workflow=True)
    headline = {"shortlisted": "Client shortlisted", "rejected": "Client did not select",
                "on_hold": "Client put on hold"}[outcome]
    _tell(db, "client.feedback", app, {sub.submitted_by, sub.created_by, app.recruiter_id}, headline,
          key=f"client.feedback:{sub.id}:{outcome}", body=feedback, exclude=actor.user_id)
    _audit(db, actor, "submission.feedback", app, submission_id=sub.id, outcome=outcome)
    db.commit()
    return sub


# --- interviews ------------------------------------------------------------------------------
@dataclass(frozen=True)
class InviteResult:
    sent: bool
    message: str | None


def _invite(db: DbSession, actor: Principal, transport: Transport, iv: Interview, app: CandidateApplication,
            *, cancelled: bool = False) -> InviteResult:
    """Send (or cancel) the candidate's calendar invitation through the messaging outbox, with all its checks."""
    req = _requirement(db, app)
    title = f"{'Cancelled: ' if cancelled else ''}Interview for {req.title} (round {iv.round_no})"
    body = ("Hi {{candidate.first_name}},\n\n" + (
        "The interview below has been cancelled. I will be in touch about next steps."
        if cancelled else
        "Your interview is on {{interview.date}} at {{interview.time}}.\n"
        + ("Join here: {{interview.link}}" if iv.mode == "video" else
           "Venue: {{interview.link}}" if iv.mode == "in_person" else "We will call you on your mobile.")
        + "\n\nPlease accept the calendar invitation, or reply if the time does not work.")
        + "\n\nRegards,\n{{recruiter.name}}")
    duration = int((iv.ends_at - iv.starts_at).total_seconds() // 60)
    link = iv.location if iv.location and iv.location.startswith("https://") else None
    try:
        draft = comms.create_draft(
            db, actor, candidate_id=app.candidate_id, channel="email", purpose="interview_invite",
            requirement_id=req.id, template_id=None, subject=title, body=body, ai_drafted=False,
            invite=comms.InviteIn(start=iv.starts_at, duration_minutes=max(15, min(duration, 480)),
                                  url=link, location=None if link else (iv.location or "Phone")),
            invite_meta={"uid": iv.invite_uid, "sequence": iv.invite_sequence, "cancelled": cancelled})
        sent = comms.send(db, actor, draft.id)
        if sent.status == "queued":
            comms.deliver_due(db, transport, only=sent.id)
            db.refresh(sent)
    except AppError as exc:
        return InviteResult(False, str(exc))
    return InviteResult(sent.status in ("sent", "queued", "pending_approval"),
                        {"pending_approval": "The invitation is waiting for approval.",
                         "queued": "The invitation will be sent after quiet hours.",
                         "failed": sent.error}.get(sent.status))


def schedule_interview(db: DbSession, actor: Principal, transport: Transport, application_id: uuid.UUID, *,
                       round_type: str, mode: str, starts_at: datetime, duration_minutes: int, location: str | None,
                       interviewers: list[dict[str, Any]], notes: str | None,
                       send_invite: bool) -> tuple[Interview, InviteResult | None]:
    _need(actor, "interview.manage")
    app = _app(db, actor, application_id, for_update=True)
    if mode == "video" and not (location or "").startswith("https://"):
        raise Unprocessable("Add the meeting link (https://…) for a video interview.")
    rounds = db.scalar(select(func.count()).select_from(Interview).where(Interview.application_id == app.id,
                                                                         Interview.status != "cancelled")) or 0
    iv = Interview(application_id=app.id, round_no=rounds + 1, round_type=round_type, mode=mode, starts_at=starts_at,
                   ends_at=starts_at + timedelta(minutes=duration_minutes), location=location,
                   interviewers=interviewers, notes=notes, invite_uid=f"{uuid.uuid4()}@leadic-recruit",
                   created_by=actor.user_id)
    db.add(iv)
    db.flush()
    pipeline.transition(db, actor, app, "interview_scheduled", f"Round {iv.round_no} ({round_type})", workflow=True)
    _tell(db, "interview.scheduled", app, iv.internal_user_ids, "You are interviewing", key=f"interview:{iv.id}:added",
          body=f"Round {iv.round_no} ({round_type}), {notices.when(iv.starts_at)}.", exclude=actor.user_id)
    _audit(db, actor, "interview.scheduled", app, interview_id=iv.id, round=iv.round_no)
    db.commit()
    return iv, (_invite(db, actor, transport, iv, app) if send_invite else None)


def _interview(db: DbSession, actor: Principal, interview_id: uuid.UUID) -> tuple[Interview, CandidateApplication]:
    iv = db.scalar(select(Interview).where(Interview.id == interview_id).with_for_update())
    if iv is None:
        raise NotFound("Interview not found.")
    return iv, pipeline.visible_application(db, actor, iv.application_id, for_update=True)


def reschedule(db: DbSession, actor: Principal, transport: Transport, interview_id: uuid.UUID, *,
               starts_at: datetime, duration_minutes: int, location: str | None,
               send_invite: bool) -> tuple[Interview, InviteResult | None]:
    _need(actor, "interview.manage")
    iv, app = _interview(db, actor, interview_id)
    if iv.status != "scheduled":
        raise Conflict("Only a scheduled interview can be moved.")
    iv.starts_at, iv.ends_at = starts_at, starts_at + timedelta(minutes=duration_minutes)
    iv.location = location if location is not None else iv.location
    iv.invite_sequence += 1  # same calendar entry, updated
    _tell(db, "interview.scheduled", app, iv.internal_user_ids, "Interview moved",
          key=f"interview:{iv.id}:moved:{iv.invite_sequence}", body=f"Now {notices.when(iv.starts_at)}.",
          exclude=actor.user_id)
    _audit(db, actor, "interview.rescheduled", app, interview_id=iv.id)
    db.commit()
    return iv, (_invite(db, actor, transport, iv, app) if send_invite else None)


def cancel_interview(db: DbSession, actor: Principal, transport: Transport, interview_id: uuid.UUID, *,
                     reason: str, notify: bool) -> tuple[Interview, InviteResult | None]:
    _need(actor, "interview.manage")
    iv, app = _interview(db, actor, interview_id)
    if iv.status != "scheduled":
        raise Conflict("Only a scheduled interview can be cancelled.")
    iv.status, iv.notes = "cancelled", "\n".join(x for x in (iv.notes, f"Cancelled: {reason}") if x)
    iv.invite_sequence += 1
    _tell(db, "interview.scheduled", app, iv.internal_user_ids, "Interview cancelled",
          key=f"interview:{iv.id}:cancelled", body=reason, exclude=actor.user_id)
    _audit(db, actor, "interview.cancelled", app, interview_id=iv.id)
    db.commit()
    return iv, (_invite(db, actor, transport, iv, app, cancelled=True) if notify else None)


def record_feedback(db: DbSession, actor: Principal, interview_id: uuid.UUID, *, interviewer_user_id: uuid.UUID | None,
                    interviewer_name: str | None, ratings: dict[str, int], recommendation: str,
                    comments: str | None) -> InterviewFeedback:
    """Recorded by an interviewer who is a LeadIC user, or by a recruiter on behalf of a client interviewer."""
    iv = db.scalar(select(Interview).where(Interview.id == interview_id).with_for_update())
    if iv is None:
        raise NotFound("Interview not found.")
    listed = {str(i.get("user_id")) for i in iv.interviewers if i.get("user_id")}
    if not actor.can("interview.manage") and str(actor.user_id) not in listed:
        raise PermissionDenied("Only the interviewers or the recruiters can record feedback.")
    app = pipeline.visible_application(db, actor, iv.application_id, for_update=True) if actor.can(
        "interview.manage") else db.get(CandidateApplication, iv.application_id)
    if app is None or iv.status == "cancelled":
        raise Conflict("Feedback cannot be recorded for a cancelled interview.")
    if interviewer_user_id is None and not (interviewer_name or "").strip():
        interviewer_user_id = actor.user_id
    name = interviewer_name
    if interviewer_user_id is not None:
        u = db.get(User, interviewer_user_id)
        if u is None:
            raise NotFound("Interviewer not found.")
        name = u.full_name
    if recommendation == "no_hire" and not (comments or "").strip():
        raise Unprocessable("Add comments explaining the recommendation.")
    fb = InterviewFeedback(interview_id=iv.id, interviewer_user_id=interviewer_user_id, interviewer_name=name or "",
                           ratings=ratings, recommendation=recommendation, comments=comments,
                           recorded_by=actor.user_id)
    db.add(fb)
    if iv.status == "scheduled":
        iv.status = "completed"
        if app.stage.code == "interview_scheduled":
            pipeline.transition(db, actor, app, "interview_completed", f"Round {iv.round_no} completed",
                                workflow=True)
    _audit(db, actor, "interview.feedback_recorded", app, interview_id=iv.id, recommendation=recommendation)
    db.commit()
    return fb


def no_show(db: DbSession, actor: Principal, interview_id: uuid.UUID) -> Interview:
    _need(actor, "interview.manage")
    iv, app = _interview(db, actor, interview_id)
    if iv.status != "scheduled":
        raise Conflict("Only a scheduled interview can be marked as a no-show.")
    iv.status = "no_show"
    _audit(db, actor, "interview.no_show", app, interview_id=iv.id)
    db.commit()
    return iv


# --- offers and joining ----------------------------------------------------------------------
def _offer(db: DbSession, actor: Principal, offer_id: uuid.UUID) -> tuple[Offer, CandidateApplication]:
    o = db.scalar(select(Offer).where(Offer.id == offer_id).with_for_update())
    if o is None:
        raise NotFound("Offer not found.")
    return o, pipeline.visible_application(db, actor, o.application_id, for_update=True)


def _require_ctc_access(db: DbSession, actor: Principal, app: CandidateApplication) -> Candidate:
    c = _candidate(db, app)
    if not access_for(db, actor, [c])[c.id].compensation:
        raise PermissionDenied("Offers need access to the candidate's CTC.")
    return c


def create_offer(db: DbSession, actor: Principal, application_id: uuid.UUID, *, designation: str,
                 offered_ctc: Decimal, joining_date: date | None, notes: str | None) -> Offer:
    _need(actor, "offer.manage")
    app = _app(db, actor, application_id, for_update=True)
    c = _require_ctc_access(db, actor, app)
    if db.scalar(select(Offer.id).where(Offer.application_id == app.id, Offer.status.in_(OPEN_OFFER))):
        raise Conflict("This candidate already has an open offer for this requirement.")
    o = Offer(application_id=app.id, designation=designation, offered_ctc=offered_ctc, expected_ctc=c.expected_ctc,
              joining_date=joining_date, notes=notes, created_by=actor.user_id)
    db.add(o)
    db.flush()
    if app.stage.code not in ("selected",):
        pipeline.transition(db, actor, app, "selected", "Offer being prepared", workflow=True)
    _audit(db, actor, "offer.drafted", app, offer_id=o.id)
    db.commit()
    return o


def update_offer(db: DbSession, actor: Principal, offer_id: uuid.UUID, *, designation: str, offered_ctc: Decimal,
                 joining_date: date | None, notes: str | None) -> Offer:
    _need(actor, "offer.manage")
    o, app = _offer(db, actor, offer_id)
    _require_ctc_access(db, actor, app)
    if o.status != "draft":
        raise Conflict("Only a draft offer can be changed.")
    o.designation, o.offered_ctc, o.joining_date, o.notes = designation, offered_ctc, joining_date, notes
    db.commit()
    return o


def submit_offer(db: DbSession, actor: Principal, offer_id: uuid.UUID) -> Offer:
    _need(actor, "offer.manage")
    o, app = _offer(db, actor, offer_id)
    if o.status != "draft":
        raise Conflict("This offer has already been sent for approval.")
    if actor.can("offer.approve"):
        _self_approved(db, actor, "offer", app, o.id, None)
        o.status, o.approved_by, o.approved_at = "approved", actor.user_id, utcnow()
    else:
        _request(db, actor, "offer", app, o.id, None)
        o.status = "pending_approval"
    _audit(db, actor, "offer.submitted", app, offer_id=o.id, status=o.status)
    db.commit()
    return o


def release_offer(db: DbSession, actor: Principal, offer_id: uuid.UUID) -> Offer:
    """The approved offer has been given to the candidate (the letter itself is issued outside LeadIC Recruit)."""
    _need(actor, "offer.manage")
    o, app = _offer(db, actor, offer_id)
    if o.status != "approved":
        raise Conflict("Only an approved offer can be released.")
    o.status, o.released_at = "released", utcnow()
    pipeline.transition(db, actor, app, "offer_released", "Offer released", workflow=True)
    _audit(db, actor, "offer.released", app, offer_id=o.id)
    db.commit()
    return o


def offer_response(db: DbSession, actor: Principal, offer_id: uuid.UUID, *, accepted: bool, reason: str | None,
                   joining_date: date | None) -> Offer:
    _need(actor, "offer.manage")
    o, app = _offer(db, actor, offer_id)
    if o.status != "released":
        raise Conflict("Record the candidate's answer after the offer is released.")
    o.responded_at = utcnow()
    if accepted:
        o.status = "accepted"
        o.joining_date = joining_date or o.joining_date
        db.add(JoiningRecord(offer_id=o.id, expected_on=o.joining_date))
        pipeline.transition(db, actor, app, "offer_accepted", "Offer accepted", workflow=True)
    else:
        if not (reason or "").strip():
            raise Unprocessable("Record why the candidate declined.")
        o.status, o.decline_reason = "declined", reason
        pipeline.transition(db, actor, app, "offer_declined", f"Declined: {reason}", workflow=True)
    detail = (f"Expected joining {o.joining_date:%d %b %Y}." if o.joining_date else None) if accepted else reason
    _tell(db, "offer.followup", app, {o.created_by, o.approved_by}, "Offer accepted" if accepted else "Offer declined",
          key=f"offer.answer:{o.id}", body=detail, exclude=actor.user_id)
    _audit(db, actor, "offer.answered", app, offer_id=o.id, accepted=accepted)
    db.commit()
    return o


def revoke_offer(db: DbSession, actor: Principal, offer_id: uuid.UUID, reason: str) -> Offer:
    _need(actor, "offer.approve")
    o, app = _offer(db, actor, offer_id)
    if o.status not in ("approved", "released", "accepted"):
        raise Conflict("This offer cannot be revoked.")
    o.status, o.decline_reason = "revoked", reason
    pipeline.transition(db, actor, app, "not_selected", f"Offer revoked: {reason}", workflow=True)
    _audit(db, actor, "offer.revoked", app, offer_id=o.id)
    db.commit()
    return o


def update_joining(db: DbSession, actor: Principal, joining_id: uuid.UUID, *, status: str,
                   expected_on: date | None, joined_on: date | None, note: str | None) -> JoiningRecord:
    _need(actor, "offer.manage")
    j = db.scalar(select(JoiningRecord).where(JoiningRecord.id == joining_id).with_for_update())
    if j is None:
        raise NotFound("Joining record not found.")
    _offer_row, app = _offer(db, actor, j.offer_id)
    if j.status in ("joined", "no_show"):
        raise Conflict("Joining is already closed.")
    j.note = note or j.note
    if status == "deferred" or status == "awaiting":
        j.status, j.expected_on = status, expected_on or j.expected_on
        if app.stage.code == "offer_accepted":
            pipeline.transition(db, actor, app, "notice_period", "Serving notice", workflow=True)
    elif status == "joined":
        j.status, j.joined_on, j.confirmed_by = "joined", joined_on or date.today(), actor.user_id  # noqa: DTZ011
        pipeline.transition(db, actor, app, "joined", "Joined", workflow=True)
    else:
        if not (note or "").strip():
            raise Unprocessable("Record what happened.")
        j.status, j.confirmed_by = "no_show", actor.user_id
        pipeline.transition(db, actor, app, "withdrawn", f"Did not join: {note}", workflow=True)
    if j.status in ("joined", "no_show"):
        _tell(db, "joining.confirmation", app, {_offer_row.created_by, app.recruiter_id},
              "Joined" if j.status == "joined" else "Did not join", key=f"joining.closed:{j.id}", body=note,
              exclude=actor.user_id)
    _audit(db, actor, "joining.updated", app, joining_id=j.id, status=j.status)
    db.commit()
    return j


# --- application overview -------------------------------------------------------------------
@dataclass(frozen=True)
class Overview:
    app: CandidateApplication
    candidate: Candidate
    requirement: JobRequirement
    can_see_ctc: bool
    screenings: list[Screening]
    approvals: list[ApprovalRequest]
    submissions: list[ClientSubmission]
    interviews: list[tuple[Interview, list[InterviewFeedback]]]
    offers: list[tuple[Offer, JoiningRecord | None]]


def overview(db: DbSession, principal: Principal, application_id: uuid.UUID) -> Overview:
    app = pipeline.visible_application(db, principal, application_id)
    c = _candidate(db, app)

    def of(model: Any, order: Any) -> list[Any]:
        return list(db.scalars(select(model).where(model.application_id == app.id).order_by(order)))

    interviews = of(Interview, Interview.round_no)
    fb: dict[uuid.UUID, list[InterviewFeedback]] = {}
    for f in db.scalars(select(InterviewFeedback).where(InterviewFeedback.interview_id.in_([i.id for i in interviews]))
                        .order_by(InterviewFeedback.created_at)):
        fb.setdefault(f.interview_id, []).append(f)
    offers = of(Offer, Offer.created_at)
    joins = {j.offer_id: j for j in db.scalars(select(JoiningRecord).where(
        JoiningRecord.offer_id.in_([o.id for o in offers])))}
    return Overview(app, c, _requirement(db, app), access_for(db, principal, [c])[c.id].compensation,
                    of(Screening, Screening.created_at), of(ApprovalRequest, ApprovalRequest.created_at),
                    of(ClientSubmission, ClientSubmission.created_at),
                    [(i, fb.get(i.id, [])) for i in interviews], [(o, joins.get(o.id)) for o in offers])


def upcoming_interviews(db: DbSession, principal: Principal, days: int = 14) -> list[tuple[Interview,
                                                                                         CandidateApplication]]:
    from app.modules.requirements.scoping import visible_requirements

    now = utcnow()
    rows = db.execute(select(Interview, CandidateApplication)
                      .join(CandidateApplication, CandidateApplication.id == Interview.application_id)
                      .join(JobRequirement, JobRequirement.id == CandidateApplication.requirement_id)
                      .where(Interview.status == "scheduled", Interview.starts_at >= now - timedelta(hours=12),
                             Interview.starts_at <= now + timedelta(days=days), visible_requirements(principal))
                      .order_by(Interview.starts_at)).unique().all()
    return [(i, a) for i, a in rows]


# --- board: several candidates at once -------------------------------------------------------
BULK_LIMIT = 50


def bulk_move(db: DbSession, actor: Principal, requirement_id: uuid.UUID, application_ids: list[uuid.UUID],
              stage: str, reason: str | None) -> dict[str, str]:
    _need(actor, "application.manage")
    results: dict[str, str] = {}
    for aid in application_ids[:BULK_LIMIT]:
        try:
            app = pipeline.visible_application(db, actor, aid, for_update=True)
            if app.requirement_id != requirement_id:
                raise NotFound("Not in this requirement.")
            pipeline.transition(db, actor, app, stage, reason)
            db.commit()
            results[str(aid)] = "moved"
        except AppError as exc:
            db.rollback()
            results[str(aid)] = str(exc)
    return results


def bulk_message(db: DbSession, actor: Principal, requirement_id: uuid.UUID, application_ids: list[uuid.UUID], *,
                 subject: str, body: str, template_id: uuid.UUID | None, purpose: str) -> tuple[uuid.UUID,
                                                                                               dict[str, str]]:
    """Drafts one email per candidate in a batch that a manager approves (bulk messages always need approval)."""
    _need(actor, "message.draft")
    if len(application_ids) > BULK_LIMIT:
        raise Unprocessable(f"Message at most {BULK_LIMIT} candidates at a time.")
    batch = uuid.uuid4()
    results: dict[str, str] = {}
    for aid in application_ids:
        draft_id: uuid.UUID | None = None
        try:
            app = pipeline.visible_application(db, actor, aid)
            if app.requirement_id != requirement_id:
                raise NotFound("Not in this requirement.")
            draft_id = comms.create_draft(
                db, actor, candidate_id=app.candidate_id, channel="email", purpose=purpose,
                requirement_id=requirement_id, template_id=template_id, subject=subject, body=body, invite=None,
                ai_drafted=False, bulk_batch_id=batch).id
            comms.send(db, actor, draft_id)
            results[str(aid)] = "waiting for approval"
        except AppError as exc:
            db.rollback()
            if draft_id is not None:  # failed its checks: not left behind as a draft
                comms.cancel(db, actor, draft_id)
            results[str(aid)] = str(exc)
    return batch, results
