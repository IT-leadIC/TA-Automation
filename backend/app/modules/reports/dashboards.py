"""Admin, manager and recruiter dashboards (specification section 16)."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import and_, case, distinct, func, select
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import utcnow
from app.core.config import get_settings
from app.modules.ai.models import AIAnalysisResult
from app.modules.clients.models import Client
from app.modules.comms.models import Communication, Mailbox
from app.modules.dedupe.models import CandidateMergeHistory, DuplicateReviewCase
from app.modules.hiring.models import ApprovalRequest, Interview, InterviewFeedback, JoiningRecord, Offer
from app.modules.identity.models import SystemSetting, User
from app.modules.identity.principal import Principal
from app.modules.notifications.models import Notification
from app.modules.pipeline.models import CandidateApplication, PipelineStage
from app.modules.reports.metrics import GOOD_MATCH, IST, Period, Scope, funnel, pairs, today
from app.modules.requirements.models import JobRequirement, RequirementAssignment
from app.modules.requirements.service import assignable_users
from app.modules.sourcing.models import ImportBatch, ImportRow, IntegrationConfiguration
from app.modules.talent.models import Candidate

TARGETS_KEY = "recruiter_targets"
BACKUP_STALE = timedelta(hours=36)


def _ops_status(name: str) -> dict[str, Any] | None:
    """Status files written by deploy/backup/*.sh into the documents volume (absent outside the server)."""
    path = Path(get_settings().storage_dir).parent / "ops" / name
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def backup_health() -> dict[str, Any]:
    b, r = _ops_status("backup-status.json"), _ops_status("restore-test-status.json")
    last = datetime.fromisoformat(b["finished_at"].replace("Z", "+00:00")) if b and b.get("finished_at") else None
    return {
        "last_backup_at": last, "backup_ok": bool(b and b.get("ok") and last and utcnow() - last < BACKUP_STALE),
        "last_restore_test_at": r.get("finished_at") if r else None, "restore_test_ok": bool(r and r.get("ok")),
    }
WORKING = ("active", "on_hold")


# --- targets ----------------------------------------------------------------------------------
class Targets(BaseModel):
    daily_sourced: int = Field(10, ge=0, le=1000)
    monthly_sourced: int = Field(150, ge=0, le=20000)
    monthly_submissions: int = Field(10, ge=0, le=2000)
    monthly_joins: int = Field(1, ge=0, le=500)


class TargetSettings(BaseModel):
    default: Targets = Field(default_factory=Targets)
    people: dict[str, Targets] = Field(default_factory=dict)  # user id -> their own targets


def load_targets(db: DbSession) -> TargetSettings:
    row = db.get(SystemSetting, TARGETS_KEY)
    return TargetSettings.model_validate(row.value) if row else TargetSettings()


def save_targets(db: DbSession, actor: Principal, t: TargetSettings) -> TargetSettings:
    row = db.get(SystemSetting, TARGETS_KEY)
    value = t.model_dump()
    if row is None:
        db.add(SystemSetting(key=TARGETS_KEY, value=value, updated_by=actor.user_id))
    else:
        row.value, row.updated_by = value, actor.user_id
    audit.record(db, "reports.targets_changed", actor_id=actor.user_id, entity_type="settings", after=value,
                 ip=actor.ip)
    db.commit()
    return t


def targets_for(db: DbSession, user_id: uuid.UUID) -> Targets:
    s = load_targets(db)
    return s.people.get(str(user_id), s.default)


# --- helpers ----------------------------------------------------------------------------------
def _month_start(d: date) -> date:
    return d.replace(day=1)


def _months_back(n: int) -> list[date]:
    first = _month_start(today())
    out = []
    for _ in range(n):
        out.append(first)
        first = _month_start(first - timedelta(days=1))
    return list(reversed(out))


def _per_month(db: DbSession, col: Any, *where: Any, months: int = 12, is_date: bool = False) -> list[dict[str, Any]]:
    """Counts per calendar month (IST) for the last ``months`` months, including empty months."""
    starts = _months_back(months)
    since: date | datetime = starts[0] if is_date else datetime.combine(starts[0], datetime.min.time(), IST)
    bucket = func.date_trunc("month", col if is_date else func.timezone("Asia/Kolkata", col))
    got = {r[0].date(): r[1] for r in db.execute(select(bucket, func.count()).where(col >= since, *where)
                                                 .group_by(bucket))}
    return [{"month": m.isoformat(), "count": got.get(m, 0)} for m in starts]


def _last(days: int) -> Period:
    end = today()
    return Period(end - timedelta(days=days - 1), end)


def _count(db: DbSession, stmt: Any) -> int:
    return int(db.scalar(stmt) or 0)


# --- admin ------------------------------------------------------------------------------------
def admin(db: DbSession) -> dict[str, Any]:
    p30 = _last(30)
    week = utcnow() - timedelta(days=7)
    totals = {
        "users": _count(db, select(func.count()).select_from(User).where(User.is_active.is_(True))),
        "clients": _count(db, select(func.count()).select_from(Client).where(Client.status == "active")),
        "active_requirements": _count(db, select(func.count()).select_from(JobRequirement)
                                      .where(JobRequirement.status == "active")),
        "candidates": _count(db, select(func.count()).select_from(Candidate).where(Candidate.status == "active")),
    }
    outcome = func.coalesce(ImportRow.outcome, "pending")
    sourcing = [dict(r._mapping) for r in db.execute(
        select(ImportBatch.source, func.count(distinct(ImportBatch.id)).label("imports"),
               func.count(ImportRow.id).label("rows"),
               func.count(case((outcome == "created", 1))).label("created"),
               func.count(case((outcome == "attached", 1))).label("attached"),
               func.count(case((outcome == "flagged", 1))).label("flagged"),
               func.count(case((outcome == "rejected", 1))).label("rejected"))
        .select_from(ImportBatch).outerjoin(ImportRow, ImportRow.batch_id == ImportBatch.id)
        .where(p30.has(ImportBatch.created_at)).group_by(ImportBatch.source).order_by(ImportBatch.source))]
    mailboxes = pairs(db, select(Mailbox.status, func.count()).group_by(Mailbox.status))
    health = {
        "connectors": [{"key": c.key, "mode": c.mode} for c in db.scalars(select(IntegrationConfiguration)
                                                                           .order_by(IntegrationConfiguration.key))],
        "mailboxes_ok": mailboxes.get("ok", 0), "mailboxes_failed": mailboxes.get("failed", 0),
        "mailboxes_unverified": mailboxes.get("unverified", 0),
        "emails_failed_7d": _count(db, select(func.count()).select_from(Communication).where(
            Communication.status == "failed", Communication.created_at >= week)),
        "notification_emails_failed_7d": _count(db, select(func.count()).select_from(Notification).where(
            Notification.email_state == "failed", Notification.created_at >= week)),
        "ai_calls_7d": _count(db, select(func.count()).select_from(AIAnalysisResult).where(
            AIAnalysisResult.created_at >= week)),
        "ai_failures_7d": _count(db, select(func.count()).select_from(AIAnalysisResult).where(
            AIAnalysisResult.created_at >= week, AIAnalysisResult.status == "error")),
        **backup_health(),
    }
    D = DuplicateReviewCase
    duplicates = {
        "waiting": _count(db, select(func.count()).select_from(D).where(D.status.in_(("open", "investigating")))),
        "found_30d": _count(db, select(func.count()).select_from(D).where(p30.has(D.created_at))),
        "merged_30d": _count(db, select(func.count()).select_from(CandidateMergeHistory)
                             .where(p30.has(CandidateMergeHistory.merged_at))),
        "kept_separate_30d": _count(db, select(func.count()).select_from(D).where(
            D.status == "kept_separate", p30.has(D.updated_at))),
    }
    joined_by_client = [dict(r._mapping) for r in db.execute(
        select(Client.name.label("client"), func.count().label("joined")).select_from(JoiningRecord)
        .join(Offer, Offer.id == JoiningRecord.offer_id)
        .join(CandidateApplication, CandidateApplication.id == Offer.application_id)
        .join(JobRequirement, JobRequirement.id == CandidateApplication.requirement_id)
        .join(Client, Client.id == JobRequirement.client_id)
        .where(JoiningRecord.status == "joined", JoiningRecord.joined_on >= _months_back(12)[0])
        .group_by(Client.name).order_by(func.count().desc()).limit(10))]
    return {
        "totals": totals,
        "candidate_growth": _per_month(db, Candidate.created_at),
        "sourcing": sourcing,
        "integration_health": health,
        "duplicates": duplicates,
        "funnel_30d": (funnel(db, Scope(), p30, "all") or [{}])[0],
        "hires_by_month": _per_month(db, JoiningRecord.joined_on, JoiningRecord.status == "joined", is_date=True),
        "hires_by_client": joined_by_client,
    }


# --- manager ----------------------------------------------------------------------------------
def requirement_progress(db: DbSession, scope: Scope, p: Period) -> list[dict[str, Any]]:
    reqs = list(db.scalars(select(JobRequirement).where(JobRequirement.status.in_(WORKING))
                           .order_by(JobRequirement.deadline.asc().nullslast(), JobRequirement.created_at)))
    if scope.own:
        mine = set(db.scalars(select(RequirementAssignment.requirement_id).where(
            RequirementAssignment.recruiter_id == scope.own, RequirementAssignment.unassigned_at.is_(None))))
        reqs = [r for r in reqs if r.id in mine]
    all_time = Period(date(2000, 1, 1), today())
    progress = {r["id"]: r for r in funnel(db, scope, all_time, "requirement")}
    now, d = utcnow(), today()
    out = []
    for r in reqs:
        f = progress.get(r.id, {})
        target = (sum(a.sourcing_target or 0 for a in r.assignments if a.unassigned_at is None
                      and (not scope.own or a.recruiter_id == scope.own)) or r.sourcing_target)
        out.append({
            "id": str(r.id), "code": r.code, "title": r.title, "client": r.client.name, "status": r.status,
            "priority": r.priority, "vacancies": r.vacancies, "sourcing_target": target,
            "sourced": f.get("added", 0), "submitted": f.get("submitted", 0), "interviewed": f.get("interviewed", 0),
            "offered": f.get("offered", 0), "joined": f.get("joined", 0),
            "age_days": (now - (r.activated_at or r.created_at)).days,
            "deadline": r.deadline.isoformat() if r.deadline else None,
            "overdue": bool(r.deadline and r.deadline < d),
        })
    return out


def workload(db: DbSession) -> list[dict[str, Any]]:
    people = assignable_users(db)
    ids = [u.id for u in people]
    active = pairs(db, select(RequirementAssignment.recruiter_id, func.count()).join(
        JobRequirement, JobRequirement.id == RequirementAssignment.requirement_id).where(
        RequirementAssignment.unassigned_at.is_(None), JobRequirement.status.in_(WORKING),
        RequirementAssignment.recruiter_id.in_(ids)).group_by(RequirementAssignment.recruiter_id))
    open_apps = pairs(db, select(CandidateApplication.recruiter_id, func.count()).join(
        PipelineStage, PipelineStage.id == CandidateApplication.stage_id).join(
        JobRequirement, JobRequirement.id == CandidateApplication.requirement_id).where(
        PipelineStage.category.in_(("open", "active")), JobRequirement.status.in_(WORKING),
        CandidateApplication.recruiter_id.in_(ids)).group_by(CandidateApplication.recruiter_id))
    soon = utcnow() + timedelta(days=7)
    interviews = pairs(db, select(CandidateApplication.recruiter_id, func.count()).select_from(Interview).join(
        CandidateApplication, CandidateApplication.id == Interview.application_id).where(
        Interview.status == "scheduled", Interview.starts_at >= utcnow(), Interview.starts_at <= soon,
        CandidateApplication.recruiter_id.in_(ids)).group_by(CandidateApplication.recruiter_id))
    waiting = pairs(db, select(ApprovalRequest.requested_by, func.count()).where(
        ApprovalRequest.status == "pending", ApprovalRequest.requested_by.in_(ids))
        .group_by(ApprovalRequest.requested_by))
    rows = [{"id": str(u.id), "recruiter": u.full_name, "requirements": active.get(u.id, 0),
             "open_candidates": open_apps.get(u.id, 0), "interviews_next_7d": interviews.get(u.id, 0),
             "awaiting_approval": waiting.get(u.id, 0)} for u in people]
    return sorted(rows, key=lambda r: (-r["requirements"], -r["open_candidates"], r["recruiter"]))


def manager(db: DbSession) -> dict[str, Any]:
    p30 = _last(30)
    kpis = funnel(db, Scope(), p30, "recruiter")
    for k in kpis:
        k["id"], k["recruiter"] = str(k["id"]) if k["id"] else None, k["recruiter"] or "Not assigned"
    return {
        "requirements": requirement_progress(db, Scope(), p30),
        "workload": workload(db),
        "funnel_30d": (funnel(db, Scope(), p30, "all") or [{}])[0],
        "recruiter_kpis": kpis,
    }


# --- recruiter --------------------------------------------------------------------------------
def pending(db: DbSession, me: uuid.UUID) -> dict[str, int]:
    now = utcnow()
    mine_apps = select(CandidateApplication.id).where(CandidateApplication.recruiter_id == me)
    given = select(InterviewFeedback.interview_id)
    return {
        "drafts": _count(db, select(func.count()).select_from(Communication).where(
            Communication.created_by == me, Communication.status == "draft")),
        "returned_messages": _count(db, select(func.count()).select_from(Communication).where(
            Communication.created_by == me, Communication.status == "rejected")),
        "awaiting_approval": _count(db, select(func.count()).select_from(ApprovalRequest).where(
            ApprovalRequest.requested_by == me, ApprovalRequest.status == "pending")),
        "feedback_missing": _count(db, select(func.count()).select_from(Interview).where(
            Interview.application_id.in_(mine_apps), Interview.status == "scheduled", Interview.ends_at < now,
            Interview.id.not_in(given))),
        "offers_unanswered": _count(db, select(func.count()).select_from(Offer).where(
            Offer.application_id.in_(mine_apps), Offer.status == "released")),
        "joining_overdue": _count(db, select(func.count()).select_from(JoiningRecord).join(
            Offer, Offer.id == JoiningRecord.offer_id).where(
            Offer.application_id.in_(mine_apps), JoiningRecord.status.in_(("awaiting", "deferred")),
            JoiningRecord.expected_on < today())),
        "unread_notifications": _count(db, select(func.count()).select_from(Notification).where(
            Notification.user_id == me, Notification.in_app.is_(True), Notification.read_at.is_(None))),
    }


def recruiter(db: DbSession, me: uuid.UUID) -> dict[str, Any]:
    d = today()
    scope = Scope(own=me)
    month, day = Period(_month_start(d), d), Period(d, d)
    f_month = (funnel(db, scope, month, "all") or [{}])[0]
    f_day = (funnel(db, scope, day, "all") or [{}])[0]
    matched = _count(db, select(func.count()).select_from(CandidateApplication).where(
        CandidateApplication.recruiter_id == me, month.has(CandidateApplication.created_at),
        CandidateApplication.match_score >= GOOD_MATCH))
    contacted = _count(db, select(func.count(distinct(Communication.candidate_id))).where(
        Communication.created_by == me, Communication.direction == "outbound",
        and_(Communication.status.in_(("sent", "logged")),
             month.has(func.coalesce(Communication.sent_at, Communication.created_at)))))
    t = targets_for(db, me)
    return {
        "month": month.start.isoformat(),
        "targets": [
            {"key": "daily_sourced", "label": "Sourced today", "done": f_day.get("added", 0),
             "target": t.daily_sourced},
            {"key": "monthly_sourced", "label": "Sourced this month", "done": f_month.get("added", 0),
             "target": t.monthly_sourced},
            {"key": "monthly_submissions", "label": "Submitted this month", "done": f_month.get("submitted", 0),
             "target": t.monthly_submissions},
            {"key": "monthly_joins", "label": "Joined this month", "done": f_month.get("joined", 0),
             "target": t.monthly_joins},
        ],
        "this_month": {
            "sourced": f_month.get("added", 0), "matched": matched, "shortlisted": f_month.get("shortlisted", 0),
            "contacted": contacted, "interviews": f_month.get("interviewed", 0), "offers": f_month.get("offered", 0),
            "accepted": f_month.get("accepted", 0), "joined": f_month.get("joined", 0),
        },
        "requirements": requirement_progress(db, scope, month),
        "pending": pending(db, me),
    }
