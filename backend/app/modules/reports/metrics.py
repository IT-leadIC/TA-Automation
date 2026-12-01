"""Shared building blocks for dashboards and reports: the period, who may see what, and the funnel.

The funnel counts *applications that reached a step* during the period, from the stage history,
so a candidate moved backwards and forwards is counted once per step, and the numbers do not
change when a candidate later moves on.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Select, and_, case, distinct, func, literal, or_, select
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import PermissionDenied, Unprocessable
from app.modules.clients.models import Client
from app.modules.identity.models import User
from app.modules.identity.principal import Principal
from app.modules.pipeline.models import CandidateApplication, CandidateStatusHistory, PipelineStage
from app.modules.requirements.models import JobRequirement
from app.modules.talent.models import CandidateSource

IST = ZoneInfo("Asia/Kolkata")
MAX_DAYS = 731
GOOD_MATCH = 75  # the score the app shows as a strong match

# (key, label, stage codes that count as reaching the step); "added" is the application's creation.
STEPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("added", "Added to pipeline", ()),
    ("contacted", "Contacted", ("contacted", "interested", "not_interested")),
    ("screened", "Screened", ("initial_screening",)),
    ("shortlisted", "Shortlisted", ("recruiter_shortlisted", "manager_approval")),
    ("submitted", "Submitted to client", ("client_submitted",)),
    ("client_shortlisted", "Client shortlisted", ("client_shortlisted",)),
    ("interviewed", "Interview scheduled", ("interview_scheduled",)),
    ("selected", "Selected", ("selected",)),
    ("offered", "Offer released", ("offer_released",)),
    ("accepted", "Offer accepted", ("offer_accepted",)),
    ("joined", "Joined", ("joined",)),
)
STEP_KEYS = tuple(k for k, _, _ in STEPS)


@dataclass(frozen=True)
class Period:
    start: date
    end: date  # inclusive

    @property
    def since(self) -> datetime:
        return datetime.combine(self.start, time.min, IST)

    @property
    def until(self) -> datetime:
        return datetime.combine(self.end + timedelta(days=1), time.min, IST)

    def has(self, col: Any) -> ColumnElement[bool]:
        return and_(col >= self.since, col < self.until)


def today() -> date:
    return datetime.now(IST).date()


def period(start: date | None, end: date | None, *, default_days: int = 30) -> Period:
    end = end or today()
    start = start or end - timedelta(days=default_days - 1)
    if start > end:
        raise Unprocessable("The start date must be on or before the end date.")
    if (end - start).days > MAX_DAYS:
        raise Unprocessable("Choose a period of two years or less.")
    return Period(start, end)


@dataclass(frozen=True)
class Scope:
    """What the caller may see. People with only ``report.view_own`` see their own applications."""

    own: uuid.UUID | None = None
    requirement_id: uuid.UUID | None = None
    client_id: uuid.UUID | None = None
    recruiter_id: uuid.UUID | None = None
    labels: dict[str, str] = field(default_factory=dict)

    def apps(self, stmt: Select[Any]) -> Select[Any]:
        """Apply to a query that already joins CandidateApplication and JobRequirement."""
        if self.own:
            stmt = stmt.where(CandidateApplication.recruiter_id == self.own)
        if self.recruiter_id:
            stmt = stmt.where(CandidateApplication.recruiter_id == self.recruiter_id)
        if self.requirement_id:
            stmt = stmt.where(CandidateApplication.requirement_id == self.requirement_id)
        if self.client_id:
            stmt = stmt.where(JobRequirement.client_id == self.client_id)
        return stmt


def wide(principal: Principal) -> bool:
    return principal.can("report.view_all") or principal.can("report.view_team")


def scope_for(principal: Principal, *, requirement_id: uuid.UUID | None = None, client_id: uuid.UUID | None = None,
              recruiter_id: uuid.UUID | None = None) -> Scope:
    if not (wide(principal) or principal.can("report.view_own")):
        raise PermissionDenied()
    if not wide(principal):
        if recruiter_id and recruiter_id != principal.user_id:
            raise PermissionDenied("You can see reports about your own work only.")
        return Scope(own=principal.user_id, requirement_id=requirement_id, client_id=client_id)
    return Scope(requirement_id=requirement_id, client_id=client_id, recruiter_id=recruiter_id)


def first_source() -> ColumnElement[str]:
    """Where the candidate first came from (manual when no source was recorded)."""
    sub = (select(CandidateSource.source).where(CandidateSource.candidate_id == CandidateApplication.candidate_id)
           .order_by(CandidateSource.sourced_at).limit(1).scalar_subquery())
    return func.coalesce(sub, "manual")


DIMENSIONS: dict[str, list[Any]] = {
    "requirement": [JobRequirement.id, JobRequirement.code, JobRequirement.title, Client.name.label("client"),
                    JobRequirement.status],
    "recruiter": [User.id, User.full_name.label("recruiter")],
    "client": [Client.id, Client.name.label("client")],
    "origin": [CandidateApplication.origin],
    "all": [literal("All").label("all")],
}


def funnel(db: DbSession, scope: Scope, p: Period, dim: str) -> list[dict[str, Any]]:
    """One row per value of ``dim`` with the number of applications that reached each step."""
    A, H, S, R = CandidateApplication, CandidateStatusHistory, PipelineStage, JobRequirement
    group = [first_source().label("source")] if dim == "source" else DIMENSIONS[dim]
    counts = [func.count(distinct(case((p.has(A.created_at), A.id)))).label("added")]
    counts += [func.count(distinct(case((S.code.in_(codes), H.application_id)))).label(key)
               for key, _, codes in STEPS[1:]]
    stmt = (select(*group, *counts).select_from(A)
            .join(R, R.id == A.requirement_id).join(Client, Client.id == R.client_id)
            .outerjoin(User, User.id == A.recruiter_id)
            .outerjoin(H, and_(H.application_id == A.id, p.has(H.changed_at)))
            .outerjoin(S, S.id == H.to_stage_id)
            .where(or_(p.has(A.created_at), H.id.is_not(None))))
    stmt = scope.apps(stmt)
    if dim != "all":
        stmt = stmt.group_by(*group)
    rows = [dict(r._mapping) for r in db.execute(stmt)]
    return sorted(rows, key=lambda r: (-r["added"], -r["joined"]))


def pairs(db: DbSession, stmt: Any) -> dict[Any, int]:
    """A two-column (key, count) query as a dict."""
    return {k: int(v or 0) for k, v in db.execute(stmt)}


def rate(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None
