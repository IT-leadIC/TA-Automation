"""The reminder scan (runs every 15 minutes, ADR-022).

Each rule looks for work that is due and notifies the people who own it. Keys carry the date or
the state they refer to, so a reminder is sent once per situation however often the scan runs,
and a rescheduled interview or a changed deadline produces a fresh reminder.

The one automation here, the candidate interview reminder, only *prepares* an email draft in the
recruiter's Messages; sending stays with the recruiter and the usual approval rules (section 11).
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from app.core.clock import utcnow
from app.core.errors import AppError
from app.modules.comms import service as comms
from app.modules.dedupe.models import DuplicateReviewCase
from app.modules.hiring.models import ClientSubmission, Interview, InterviewFeedback, JoiningRecord, Offer
from app.modules.identity.models import User
from app.modules.identity.principal import Principal
from app.modules.notifications.service import NotificationSettings, app_link, load_settings, notify, users_with, when
from app.modules.pipeline.models import CandidateApplication, PipelineStage
from app.modules.requirements.models import JobRequirement, RequirementAssignment
from app.modules.requirements.rules import WORKING
from app.modules.talent.models import Candidate

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
# Steps where the next move is the recruiter's.
RECRUITER_STAGES = ("new", "ai_screening_pending", "recruiter_review", "contact_pending", "interested",
                    "initial_screening", "recruiter_shortlisted")
NO_SESSION = uuid.UUID(int=0)
DAILY_FROM_HOUR = 9


def _app_parts(db: DbSession, application_id: uuid.UUID) -> tuple[CandidateApplication, str, JobRequirement] | None:
    app = db.get(CandidateApplication, application_id)
    if app is None:
        return None
    c, req = db.get(Candidate, app.candidate_id), db.get(JobRequirement, app.requirement_id)
    if c is None or req is None:
        return None
    return app, c.full_name, req


def _owners(db: DbSession, req: JobRequirement) -> set[uuid.UUID]:
    people = set(db.scalars(select(RequirementAssignment.recruiter_id).where(
        RequirementAssignment.requirement_id == req.id, RequirementAssignment.unassigned_at.is_(None))))
    if req.created_by:
        people.add(req.created_by)
    return people


# --- rules ------------------------------------------------------------------------------------
def upcoming_interviews(db: DbSession, now: datetime, s: NotificationSettings) -> int:
    n = 0
    soon = list(db.scalars(select(Interview).where(Interview.status == "scheduled", Interview.starts_at > now,
                                                   Interview.starts_at <= now + timedelta(
                                                       hours=s.interview_reminder_hours))))
    for iv in soon:
        parts = _app_parts(db, iv.application_id)
        if parts is None:
            continue
        app, name, req = parts
        stamp = iv.starts_at.isoformat()
        n += notify(db, "interview.scheduled", {*iv.internal_user_ids, iv.created_by},
                    title=f"Interview soon: {name} for {req.title}",
                    body=f"Round {iv.round_no} ({iv.round_type}), {when(iv.starts_at)}.",
                    link=app_link(req.id, app.id), key=f"interview.soon:{iv.id}:{stamp}", settings=s)
        if s.candidate_interview_reminder and iv.created_by:
            n += _prepare_candidate_reminder(db, iv, app, req, s)
        db.commit()
    return n


def _principal(db: DbSession, user_id: uuid.UUID) -> Principal | None:
    """The scheduler, acting as themselves for a draft only (never for sending)."""
    u = db.get(User, user_id)
    if u is None or not u.is_active:
        return None
    return Principal(user_id=u.id, session_id=NO_SESSION, email=u.email, full_name=u.full_name, stage="active",
                     roles=u.role_codes, permissions=u.permission_codes, must_change_password=False)


def _prepare_candidate_reminder(db: DbSession, iv: Interview, app: CandidateApplication, req: JobRequirement,
                                s: NotificationSettings) -> int:
    if iv.created_by is None:
        return 0
    key = f"interview.reminder_draft:{iv.id}:{iv.starts_at.isoformat()}"
    # The notice is written first: if it already exists, the draft was prepared on an earlier run.
    created = notify(db, "interview.scheduled", [iv.created_by],
                     title=f"Reminder ready to send: {req.title} interview",
                     body="A reminder email for the candidate is in your Messages drafts. Check it and send it.",
                     link="/messages", key=key, settings=s)
    if not created:
        return 0
    actor = _principal(db, iv.created_by)
    if actor is None or not actor.can("message.draft"):
        return created
    where = ("Join here: " + iv.location if iv.mode == "video" and iv.location else
             "Venue: " + iv.location if iv.mode == "in_person" and iv.location else "We will call you on your mobile.")
    body = (f"Hi {{{{candidate.first_name}}}},\n\nA reminder that your interview for {req.title} is on "
            f"{when(iv.starts_at)}.\n{where}\n\nPlease reply if anything has changed.\n\n"
            "Regards,\n{{recruiter.name}}")
    try:
        comms.create_draft(db, actor, candidate_id=app.candidate_id, channel="email", purpose="follow_up",
                           requirement_id=req.id, template_id=None, subject=f"Reminder: your interview for {req.title}",
                           body=body, invite=None, ai_drafted=False)
    except AppError as exc:
        db.rollback()
        log.info("interview reminder draft not prepared: %s", exc)
    return created


def feedback_pending(db: DbSession, now: datetime, s: NotificationSettings) -> int:
    n = 0
    cutoff = now - timedelta(hours=s.feedback_pending_hours)
    over = list(db.scalars(select(Interview).where(Interview.status.in_(("scheduled", "completed")),
                                                   Interview.ends_at <= cutoff,
                                                   Interview.ends_at > now - timedelta(days=30))))
    for iv in over:
        given = set(db.scalars(select(InterviewFeedback.interviewer_user_id).where(
            InterviewFeedback.interview_id == iv.id)))
        missing_users = iv.internal_user_ids - given
        no_feedback_at_all = not db.scalar(select(func.count()).select_from(InterviewFeedback)
                                           .where(InterviewFeedback.interview_id == iv.id))
        if not missing_users and not no_feedback_at_all:
            continue
        parts = _app_parts(db, iv.application_id)
        if parts is None:
            continue
        app, name, req = parts
        title = f"Feedback pending: {name}, round {iv.round_no} for {req.title}"
        link = app_link(req.id, app.id)
        n += notify(db, "interview.feedback_pending", missing_users, title=title, link=link,
                    body=f"The interview ended {when(iv.ends_at)}. Record your feedback.",
                    key=f"feedback.pending:{iv.id}", settings=s)
        if no_feedback_at_all:
            n += notify(db, "interview.feedback_pending", [iv.created_by], title=title, link=link,
                        body="No feedback has been recorded for this interview yet.",
                        key=f"feedback.pending:{iv.id}", settings=s)
        db.commit()
    return n


def client_feedback_overdue(db: DbSession, now: datetime, s: NotificationSettings) -> int:
    n = 0
    cutoff = now - timedelta(days=s.client_feedback_days)
    for sub in db.scalars(select(ClientSubmission).where(ClientSubmission.status == "submitted",
                                                         ClientSubmission.submitted_at <= cutoff)):
        parts = _app_parts(db, sub.application_id)
        if parts is None:
            continue
        app, name, req = parts
        n += notify(db, "client.feedback", {sub.submitted_by, sub.created_by},
                    title=f"No client answer yet: {name} for {req.title}",
                    body=f"Submitted to {req.client.name} {s.client_feedback_days}+ days ago. "
                         "Follow up with the client.",
                    link=app_link(req.id, app.id), key=f"client.overdue:{sub.id}", settings=s)
    db.commit()
    return n


def offer_followup(db: DbSession, now: datetime, s: NotificationSettings) -> int:
    n = 0
    cutoff = now - timedelta(days=s.offer_followup_days)
    for o in db.scalars(select(Offer).where(Offer.status == "released", Offer.released_at <= cutoff)):
        parts = _app_parts(db, o.application_id)
        if parts is None:
            continue
        app, name, req = parts
        n += notify(db, "offer.followup", {o.created_by, o.approved_by},
                    title=f"Offer not answered: {name} for {req.title}",
                    body=f"Released {s.offer_followup_days}+ days ago with no answer recorded. Follow up with the "
                         "candidate.",
                    link=app_link(req.id, app.id), key=f"offer.followup:{o.id}", settings=s)
    db.commit()
    return n


def joining_due(db: DbSession, today: date, s: NotificationSettings) -> int:
    n = 0
    rows = db.execute(select(JoiningRecord, Offer).join(Offer, Offer.id == JoiningRecord.offer_id).where(
        JoiningRecord.status.in_(("awaiting", "deferred")), JoiningRecord.expected_on.is_not(None),
        JoiningRecord.expected_on <= today + timedelta(days=s.joining_reminder_days))).all()
    for j, o in rows:
        parts = _app_parts(db, o.application_id)
        if parts is None or j.expected_on is None:
            continue
        app, name, req = parts
        passed = j.expected_on < today
        when = j.expected_on.strftime("%d %b %Y")
        n += notify(db, "joining.confirmation", {o.created_by},
                    title=(f"Joining not confirmed: {name} was due {when}" if passed else
                           f"Joining on {when}: {name}"),
                    body=f"{req.title} at {req.client.name}. "
                         + ("Record whether they joined." if passed else "Confirm with the candidate."),
                    link=app_link(req.id, app.id),
                    key=f"joining:{j.id}:{j.expected_on.isoformat()}:{'passed' if passed else 'soon'}", settings=s)
    db.commit()
    return n


def deadlines(db: DbSession, today: date, s: NotificationSettings) -> int:
    n = 0
    for req in db.scalars(select(JobRequirement).where(
            JobRequirement.status.in_(tuple(WORKING)), JobRequirement.deadline.is_not(None),
            JobRequirement.deadline <= today + timedelta(days=s.deadline_warning_days))):
        if req.deadline is None:
            continue
        passed = req.deadline < today
        when = req.deadline.strftime("%d %b %Y")
        n += notify(db, "requirement.deadline", _owners(db, req),
                    title=f"{'Deadline passed' if passed else 'Deadline ' + when}: {req.title} ({req.code})",
                    body=f"{req.client.name}. " + (f"The deadline was {when}." if passed else "Due soon."),
                    link=f"/requirements/{req.id}",
                    key=f"deadline:{req.id}:{req.deadline.isoformat()}:{'passed' if passed else 'soon'}",
                    settings=s)
    db.commit()
    return n


def idle_candidates(db: DbSession, now: datetime, today: date, s: NotificationSettings) -> int:
    """One note per recruiter per day: candidates waiting at a recruiter step for too long."""
    cutoff = now - timedelta(days=s.idle_days)
    rows = db.execute(
        select(CandidateApplication.recruiter_id, CandidateApplication.requirement_id, func.count())
        .join(PipelineStage, PipelineStage.id == CandidateApplication.stage_id)
        .join(JobRequirement, JobRequirement.id == CandidateApplication.requirement_id)
        .where(PipelineStage.code.in_(RECRUITER_STAGES), CandidateApplication.stage_changed_at <= cutoff,
               CandidateApplication.recruiter_id.is_not(None), JobRequirement.status.in_(tuple(WORKING)))
        .group_by(CandidateApplication.recruiter_id, CandidateApplication.requirement_id)).all()
    per_person: dict[uuid.UUID, list[tuple[uuid.UUID, int]]] = defaultdict(list)
    for recruiter_id, requirement_id, count in rows:
        per_person[recruiter_id].append((requirement_id, count))
    n = 0
    for person, items in per_person.items():
        total = sum(c for _, c in items)
        top = max(items, key=lambda x: x[1])[0]
        link = f"/requirements/{top}" if len(items) == 1 else "/requirements"
        n += notify(db, "candidate.awaiting_action", [person],
                    title=f"{total} candidate{'s' if total != 1 else ''} waiting for you",
                    body=f"They have been at a recruiter step for more than {s.idle_days} days "
                         f"across {len(items)} requirement{'s' if len(items) != 1 else ''}.",
                    link=link, key=f"idle:{today.isoformat()}", settings=s)
    db.commit()
    return n


def duplicates_waiting(db: DbSession, today: date, s: NotificationSettings) -> int:
    open_cases = db.scalar(select(func.count()).select_from(DuplicateReviewCase)
                           .where(DuplicateReviewCase.status == "open")) or 0
    if not open_cases:
        return 0
    n = notify(db, "duplicate.review", users_with(db, "duplicate.merge"),
               title=f"{open_cases} possible duplicate{'s' if open_cases != 1 else ''} to review",
               body="Uncertain matches are never merged automatically; they wait for a person.",
               link="/duplicates", key=f"duplicates:{today.isoformat()}", settings=s)
    db.commit()
    return n


def scan(db: DbSession, now: datetime | None = None) -> dict[str, int]:
    """Run every rule. Each rule commits on its own, so one failing rule does not stop the others."""
    now = now or utcnow()
    today = now.astimezone(IST).date()
    s = load_settings(db)
    rules: dict[str, Callable[[], int]] = {
        "interviews": lambda: upcoming_interviews(db, now, s),
        "feedback": lambda: feedback_pending(db, now, s),
        "client_feedback": lambda: client_feedback_overdue(db, now, s),
        "offers": lambda: offer_followup(db, now, s),
        "joining": lambda: joining_due(db, today, s),
    }
    if now.astimezone(IST).hour >= DAILY_FROM_HOUR:  # daily notes arrive in office hours, not at midnight
        rules |= {
            "deadlines": lambda: deadlines(db, today, s),
            "idle": lambda: idle_candidates(db, now, today, s),
            "duplicates": lambda: duplicates_waiting(db, today, s),
        }
    out: dict[str, int] = {}
    for name, rule in rules.items():
        try:
            out[name] = rule()
        except Exception:
            db.rollback()
            log.exception("reminder rule failed", extra={"rule": name})
            out[name] = 0
    return out
