"""The MIS reports of specification section 16. Each returns a ``Table`` that the screen shows
and the CSV/Excel export writes. Reports hold counts and names only: no contact details or CTC."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import Float, and_, case, cast, distinct, func, select
from sqlalchemy.orm import Session as DbSession

from app.modules.clients.models import Client
from app.modules.comms.models import Communication
from app.modules.dedupe.models import CandidateMergeHistory, DuplicateReviewCase
from app.modules.hiring.models import Interview, InterviewFeedback, JoiningRecord, Offer
from app.modules.pipeline.models import CandidateApplication
from app.modules.reports.metrics import STEPS, Period, Scope, funnel, pairs, rate
from app.modules.requirements.models import JobRequirement
from app.modules.talent.models import Candidate

SOURCE_LABELS = {"naukri": "Naukri", "linkedin": "LinkedIn", "weekday": "Weekday", "referral": "Referral",
                 "careers_page": "Careers page", "job_board": "Job board", "manual": "Added by hand",
                 "import": "Spreadsheet import", "email": "Email", "other": "Other"}
ORIGIN_LABELS = {"sourced": "Sourced", "rediscovered": "Rediscovered from the database", "referral": "Referral",
                 "applied": "Applied", "added": "Added by a recruiter"}
ROUND_LABELS = {"technical": "Technical", "managerial": "Managerial", "hr": "HR", "client": "Client"}


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    kind: str = "text"  # text | int | pct | num


@dataclass
class Table:
    key: str
    title: str
    columns: list[Column]
    rows: list[dict[str, Any]]
    notes: list[str] = field(default_factory=list)


FUNNEL = [Column(k, label, "int") for k, label, _ in STEPS]
Builder = Callable[[DbSession, Scope, Period], Table]


def _total(rows: list[dict[str, Any]], label_key: str, label: str = "Total") -> dict[str, Any]:
    out: dict[str, Any] = {label_key: label}
    for k, _, _ in STEPS:
        out[k] = sum(r.get(k) or 0 for r in rows)
    return out


def _rates(r: dict[str, Any]) -> dict[str, Any]:
    r["submit_rate"] = rate(r["submitted"], r["added"])
    r["join_rate"] = rate(r["joined"], r["added"])
    return r


RATES = [Column("submit_rate", "Submitted ÷ added", "pct"), Column("join_rate", "Joined ÷ added", "pct")]


def requirement_wise(db: DbSession, scope: Scope, p: Period) -> Table:
    rows = [_rates(r) for r in funnel(db, scope, p, "requirement")]
    cols = [Column("code", "Requirement"), Column("title", "Title"), Column("client", "Client"),
            Column("status", "Status"), *FUNNEL, *RATES]
    return Table("requirements", "Requirement-wise report", cols, rows)


def recruiter_productivity(db: DbSession, scope: Scope, p: Period) -> Table:
    rows = funnel(db, scope, p, "recruiter")
    people = [r["id"] for r in rows if r["id"]]
    emails = pairs(db, select(Communication.created_by, func.count()).where(
        Communication.direction == "outbound", Communication.status == "sent", p.has(Communication.sent_at),
        Communication.created_by.in_(people)).group_by(Communication.created_by))
    logged = pairs(db, select(Communication.created_by, func.count()).where(
        Communication.direction == "outbound", Communication.status == "logged", p.has(Communication.created_at),
        Communication.created_by.in_(people)).group_by(Communication.created_by))
    interviews = pairs(db, select(Interview.created_by, func.count()).where(
        p.has(Interview.created_at), Interview.created_by.in_(people)).group_by(Interview.created_by))
    for r in rows:
        r["recruiter"] = r["recruiter"] or "Not assigned"
        r["emails"], r["logged"] = emails.get(r["id"], 0), logged.get(r["id"], 0)
        r["interviews_arranged"] = interviews.get(r["id"], 0)
        _rates(r)
    cols = [Column("recruiter", "Recruiter"), *FUNNEL, Column("emails", "Emails sent", "int"),
            Column("logged", "WhatsApp / LinkedIn / calls logged", "int"),
            Column("interviews_arranged", "Interviews arranged", "int"), *RATES]
    return Table("recruiters", "Recruiter productivity report", cols, rows)


def client_wise(db: DbSession, scope: Scope, p: Period) -> Table:
    rows = funnel(db, scope, p, "client")
    open_reqs = pairs(db, select(JobRequirement.client_id, func.count()).where(
        JobRequirement.status.in_(("active", "on_hold"))).group_by(JobRequirement.client_id))
    open_seats = pairs(db, select(JobRequirement.client_id, func.sum(JobRequirement.vacancies)).where(
        JobRequirement.status.in_(("active", "on_hold"))).group_by(JobRequirement.client_id))
    for r in rows:
        r["open_requirements"], r["open_vacancies"] = open_reqs.get(r["id"], 0), int(open_seats.get(r["id"]) or 0)
        _rates(r)
    cols = [Column("client", "Client"), Column("open_requirements", "Open requirements", "int"),
            Column("open_vacancies", "Open vacancies", "int"), *FUNNEL, *RATES]
    return Table("clients", "Client-wise hiring report", cols, rows)


def source_wise(db: DbSession, scope: Scope, p: Period) -> Table:
    rows = funnel(db, scope, p, "source")
    for r in rows:
        r["source"] = SOURCE_LABELS.get(r["source"], str(r["source"]).replace("_", " ").capitalize())
        _rates(r)
    cols = [Column("source", "Source"), *FUNNEL, *RATES]
    return Table("sources", "Source-wise candidate report", cols, rows,
                 ["Source is where the candidate's profile first came from."])


def conversion(db: DbSession, scope: Scope, p: Period) -> Table:
    totals = funnel(db, scope, p, "all")
    t = totals[0] if totals else {k: 0 for k, _, _ in STEPS}
    rows, previous = [], None
    for key, label, _ in STEPS:
        n = t.get(key) or 0
        rows.append({"step": label, "count": n, "of_added": rate(n, t.get("added") or 0),
                     "of_previous": rate(n, previous) if previous is not None else None})
        previous = n
    cols = [Column("step", "Step"), Column("count", "Candidates", "int"), Column("of_added", "% of added", "pct"),
            Column("of_previous", "% of previous step", "pct")]
    return Table("conversion", "Candidate conversion report", cols, rows,
                 ["Counts candidates who reached each step during the period; a candidate can skip steps."])


def interviews(db: DbSession, scope: Scope, p: Period) -> Table:
    Iv, F = Interview, InterviewFeedback
    stmt = (select(Iv.round_type,
                   func.count(distinct(Iv.id)).label("scheduled"),
                   func.count(distinct(case((Iv.status == "completed", Iv.id)))).label("completed"),
                   func.count(distinct(case((Iv.status == "scheduled", Iv.id)))).label("upcoming_or_open"),
                   func.count(distinct(case((Iv.status == "no_show", Iv.id)))).label("no_show"),
                   func.count(distinct(case((Iv.status == "cancelled", Iv.id)))).label("cancelled"),
                   func.count(distinct(case((F.recommendation == "hire", Iv.id)))).label("hire"),
                   func.count(distinct(case((F.recommendation == "hold", Iv.id)))).label("hold"),
                   func.count(distinct(case((F.recommendation == "no_hire", Iv.id)))).label("no_hire"))
            .select_from(Iv).join(CandidateApplication, CandidateApplication.id == Iv.application_id)
            .join(JobRequirement, JobRequirement.id == CandidateApplication.requirement_id)
            .outerjoin(F, F.interview_id == Iv.id).where(p.has(Iv.starts_at)).group_by(Iv.round_type))
    rows = [dict(r._mapping) for r in db.execute(scope.apps(stmt))]
    keys = ("scheduled", "completed", "upcoming_or_open", "no_show", "cancelled", "hire", "hold", "no_hire")
    for r in rows:
        r["round_type"] = ROUND_LABELS.get(r["round_type"], r["round_type"])
    if rows:
        rows.append({"round_type": "All rounds", **{k: sum(r[k] for r in rows) for k in keys}})
    selected = (funnel(db, scope, p, "all") or [{}])[0].get("selected", 0)
    cols = [Column("round_type", "Round"), Column("scheduled", "Interviews", "int"),
            Column("completed", "Completed", "int"), Column("upcoming_or_open", "Scheduled, no feedback yet", "int"),
            Column("no_show", "No-show", "int"), Column("cancelled", "Cancelled", "int"),
            Column("hire", "Hire", "int"), Column("hold", "Hold", "int"), Column("no_hire", "No hire", "int")]
    return Table("interviews", "Interview and selection report", cols, rows,
                 [f"Candidates selected in the period: {selected}.",
                  "Hire / hold / no hire count interviews with at least one such recommendation."])


def offers(db: DbSession, scope: Scope, p: Period) -> Table:
    Of, J = Offer, JoiningRecord
    days = func.avg(cast(func.extract("epoch", Of.responded_at - Of.released_at), Float) / 86400)
    stmt = (select(Client.id, Client.name.label("client"),
                   func.count(distinct(Of.id)).label("released"),
                   func.count(distinct(case((Of.status == "released", Of.id)))).label("awaiting"),
                   func.count(distinct(case((Of.status == "accepted", Of.id)))).label("accepted"),
                   func.count(distinct(case((Of.status == "declined", Of.id)))).label("declined"),
                   func.count(distinct(case((Of.status == "revoked", Of.id)))).label("revoked"),
                   func.count(distinct(case((J.status == "joined", J.id)))).label("joined"),
                   func.count(distinct(case((J.status == "no_show", J.id)))).label("did_not_join"),
                   days.label("days_to_answer"))
            .select_from(Of).join(CandidateApplication, CandidateApplication.id == Of.application_id)
            .join(JobRequirement, JobRequirement.id == CandidateApplication.requirement_id)
            .join(Client, Client.id == JobRequirement.client_id)
            .outerjoin(J, J.offer_id == Of.id)
            .where(p.has(Of.released_at)).group_by(Client.id, Client.name))
    rows = [dict(r._mapping) for r in db.execute(scope.apps(stmt))]
    for r in rows:
        r["acceptance_rate"] = rate(r["accepted"], r["accepted"] + r["declined"])
        r["days_to_answer"] = round(r["days_to_answer"], 1) if r["days_to_answer"] is not None else None
    cols = [Column("client", "Client"), Column("released", "Offers released", "int"),
            Column("awaiting", "Awaiting answer", "int"), Column("accepted", "Accepted", "int"),
            Column("declined", "Declined", "int"), Column("revoked", "Revoked", "int"),
            Column("acceptance_rate", "Acceptance rate", "pct"), Column("days_to_answer", "Days to answer", "num"),
            Column("joined", "Joined", "int"), Column("did_not_join", "Did not join", "int")]
    return Table("offers", "Offer and joining report", cols, rows,
                 ["Offers released in the period, by client. Amounts are not shown in reports."])


def reuse(db: DbSession, scope: Scope, p: Period) -> Table:
    rows = funnel(db, scope, p, "origin")
    A = CandidateApplication
    existing_stmt = (select(A.origin, func.count(distinct(A.id))).select_from(A)
                     .join(JobRequirement, JobRequirement.id == A.requirement_id)
                     .join(Candidate, Candidate.id == A.candidate_id)
                     .where(p.has(A.created_at), Candidate.created_at < A.created_at - timedelta(days=1))
                     .group_by(A.origin))
    existing = pairs(db, scope.apps(existing_stmt))
    for r in rows:
        r["from_database"] = existing.get(r["origin"], 0)
        r["reuse_rate"] = rate(r["from_database"], r["added"])
        r["origin"] = ORIGIN_LABELS.get(r["origin"], r["origin"])
        _rates(r)
    if rows:
        total = _total(rows, "origin")
        total["from_database"] = sum(r["from_database"] for r in rows)
        total["reuse_rate"] = rate(total["from_database"], total["added"])
        rows.append(_rates(total))
    cols = [Column("origin", "How the candidate was added"), Column("added", "Added to pipeline", "int"),
            Column("from_database", "Existing profiles reused", "int"), Column("reuse_rate", "Reuse rate", "pct"),
            *[c for c in FUNNEL if c.key != "added"], *RATES]
    return Table("reuse", "Candidate database reuse report", cols, rows,
                 ["A profile counts as reused when it existed at least a day before it was added to the requirement."])


def duplicates(db: DbSession, scope: Scope, p: Period) -> Table:
    D = DuplicateReviewCase
    stmt = (select(D.classification,
                   func.count().label("found"),
                   func.count(case((D.status.in_(("open", "investigating")), 1))).label("open"),
                   func.count(case((D.status == "merged", 1))).label("merged"),
                   func.count(case((D.status == "kept_separate", 1))).label("kept_separate"),
                   func.count(case((D.status == "superseded", 1))).label("superseded"),
                   func.avg(D.confidence).label("confidence"))
            .where(p.has(D.created_at)).group_by(D.classification))
    order = {"exact": 0, "high": 1, "medium": 2, "low": 3}
    rows = sorted((dict(r._mapping) for r in db.execute(stmt)), key=lambda r: order.get(r["classification"], 9))
    for r in rows:
        r["classification"] = str(r["classification"]).capitalize()
        r["confidence"] = round(float(r["confidence"]), 1) if r["confidence"] is not None else None
    keys = ("found", "open", "merged", "kept_separate", "superseded")
    if rows:
        rows.append({"classification": "All", **{k: sum(r[k] for r in rows) for k in keys}, "confidence": None})
    merges = db.scalar(select(func.count()).select_from(CandidateMergeHistory).where(
        p.has(CandidateMergeHistory.merged_at))) or 0
    undone = db.scalar(select(func.count()).select_from(CandidateMergeHistory).where(
        and_(CandidateMergeHistory.unmerged_at.is_not(None), p.has(CandidateMergeHistory.unmerged_at)))) or 0
    cols = [Column("classification", "Match strength"), Column("found", "Possible duplicates found", "int"),
            Column("open", "Still waiting", "int"), Column("merged", "Merged", "int"),
            Column("kept_separate", "Kept separate", "int"), Column("superseded", "Superseded", "int"),
            Column("confidence", "Average confidence %", "num")]
    return Table("duplicates", "Duplicate detection report", cols, rows,
                 [f"Merges in the period: {merges}; merges undone: {undone}.",
                  "Uncertain matches are never merged automatically."])


@dataclass(frozen=True)
class ReportDef:
    key: str
    title: str
    description: str
    build: Builder


REPORTS: tuple[ReportDef, ...] = (
    ReportDef("requirements", "Requirement-wise", "Progress of each requirement through the pipeline.",
              requirement_wise),
    ReportDef("recruiters", "Recruiter productivity", "What each recruiter moved forward, and their outreach.",
              recruiter_productivity),
    ReportDef("clients", "Client-wise hiring", "Open demand and hiring progress for each client.", client_wise),
    ReportDef("sources", "Source-wise candidates", "Which sources produce candidates who get submitted and hired.",
              source_wise),
    ReportDef("conversion", "Candidate conversion", "How many candidates reach each step, and the drop between steps.",
              conversion),
    ReportDef("interviews", "Interviews and selection", "Interviews by round, outcomes and recommendations.",
              interviews),
    ReportDef("offers", "Offers and joining", "Offers released, answers, acceptance rate and joining.", offers),
    ReportDef("reuse", "Candidate database reuse", "How often existing profiles are reused for new requirements.",
              reuse),
    ReportDef("duplicates", "Duplicate detection", "Possible duplicates found and how they were resolved.",
              duplicates),
)
BY_KEY = {r.key: r for r in REPORTS}


def jsonable(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ids become strings (they let the screen link a row; exports write only the columns)."""
    return [{k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in r.items()} for r in rows]
