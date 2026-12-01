"""Dashboards, reports, exports and recruiter targets."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from app.core import audit
from app.core.errors import NotFound, PermissionDenied
from app.modules.identity.deps import CurrentPrincipal, DbDep, require_permission
from app.modules.identity.principal import Principal
from app.modules.reports import dashboards, export
from app.modules.reports.metrics import Scope, period, scope_for, wide
from app.modules.reports.tables import BY_KEY, REPORTS, jsonable

router = APIRouter(tags=["reports"])
CanAll = Annotated[Principal, Depends(require_permission("report.view_all"))]
CanTeam = Annotated[Principal, Depends(require_permission("report.view_team"))]
CanOwn = Annotated[Principal, Depends(require_permission("report.view_own"))]
CanAssign = Annotated[Principal, Depends(require_permission("requirement.assign"))]


# --- dashboards -------------------------------------------------------------------------------
class Funnel(BaseModel):
    added: int = 0
    contacted: int = 0
    screened: int = 0
    shortlisted: int = 0
    submitted: int = 0
    client_shortlisted: int = 0
    interviewed: int = 0
    selected: int = 0
    offered: int = 0
    accepted: int = 0
    joined: int = 0


class Totals(BaseModel):
    users: int
    clients: int
    active_requirements: int
    candidates: int


class MonthCount(BaseModel):
    month: date
    count: int


class SourcingRow(BaseModel):
    source: str
    imports: int
    rows: int
    created: int
    attached: int
    flagged: int
    rejected: int


class Connector(BaseModel):
    key: str
    mode: str


class Health(BaseModel):
    connectors: list[Connector]
    mailboxes_ok: int
    mailboxes_failed: int
    mailboxes_unverified: int
    emails_failed_7d: int
    notification_emails_failed_7d: int
    ai_calls_7d: int
    ai_failures_7d: int
    last_backup_at: datetime | None
    backup_ok: bool  # a successful backup in the last 36 hours
    last_restore_test_at: datetime | None
    restore_test_ok: bool


class DuplicateStats(BaseModel):
    waiting: int
    found_30d: int
    merged_30d: int
    kept_separate_30d: int


class ClientHires(BaseModel):
    client: str
    joined: int


class AdminDashboard(BaseModel):
    totals: Totals
    candidate_growth: list[MonthCount]
    sourcing: list[SourcingRow]
    integration_health: Health
    duplicates: DuplicateStats
    funnel_30d: Funnel
    hires_by_month: list[MonthCount]
    hires_by_client: list[ClientHires]


class RequirementProgress(BaseModel):
    id: uuid.UUID
    code: str
    title: str
    client: str
    status: str
    priority: str
    vacancies: int
    sourcing_target: int | None
    sourced: int
    submitted: int
    interviewed: int
    offered: int
    joined: int
    age_days: int
    deadline: date | None
    overdue: bool


class Workload(BaseModel):
    id: uuid.UUID
    recruiter: str
    requirements: int
    open_candidates: int
    interviews_next_7d: int
    awaiting_approval: int


class RecruiterKpi(Funnel):
    id: uuid.UUID | None
    recruiter: str


class ManagerDashboard(BaseModel):
    requirements: list[RequirementProgress]
    workload: list[Workload]
    funnel_30d: Funnel
    recruiter_kpis: list[RecruiterKpi]


class TargetProgress(BaseModel):
    key: str
    label: str
    done: int
    target: int


class ThisMonth(BaseModel):
    sourced: int
    matched: int
    shortlisted: int
    contacted: int
    interviews: int
    offers: int
    accepted: int
    joined: int


class Pending(BaseModel):
    drafts: int
    returned_messages: int
    awaiting_approval: int
    feedback_missing: int
    offers_unanswered: int
    joining_overdue: int
    unread_notifications: int


class RecruiterDashboard(BaseModel):
    month: date
    targets: list[TargetProgress]
    this_month: ThisMonth
    requirements: list[RequirementProgress]
    pending: Pending


@router.get("/dashboard/admin", response_model=AdminDashboard)
def admin_dashboard(_: CanAll, db: DbDep) -> Any:
    return dashboards.admin(db)


@router.get("/dashboard/manager", response_model=ManagerDashboard)
def manager_dashboard(_: CanTeam, db: DbDep) -> Any:
    return dashboards.manager(db)


@router.get("/dashboard/me", response_model=RecruiterDashboard)
def my_dashboard(actor: CanOwn, db: DbDep) -> Any:
    return dashboards.recruiter(db, actor.user_id)


# --- reports ----------------------------------------------------------------------------------
class ReportInfo(BaseModel):
    key: str
    title: str
    description: str


class ReportColumn(BaseModel):
    key: str
    label: str
    kind: str


class ReportOut(BaseModel):
    key: str
    title: str
    start: date
    end: date
    scope: str
    columns: list[ReportColumn]
    rows: list[dict[str, Any]]
    notes: list[str]


def _can_report(actor: Principal) -> None:
    if not (wide(actor) or actor.can("report.view_own")):
        raise PermissionDenied()


def _scope_note(scope: Scope) -> str:
    return "Your own candidates" if scope.own else "All recruiters"


def _run(db: DbDep, actor: Principal, key: str, start: date | None, end: date | None,
         requirement_id: uuid.UUID | None, client_id: uuid.UUID | None,
         recruiter_id: uuid.UUID | None) -> tuple[Any, Any, Scope]:
    report = BY_KEY.get(key)
    if report is None:
        raise NotFound("Report not found.")
    scope = scope_for(actor, requirement_id=requirement_id, client_id=client_id, recruiter_id=recruiter_id)
    p = period(start, end)
    return report.build(db, scope, p), p, scope


@router.get("/reports", response_model=list[ReportInfo])
def list_reports(actor: CurrentPrincipal) -> list[ReportInfo]:
    _can_report(actor)
    return [ReportInfo(key=r.key, title=r.title, description=r.description) for r in REPORTS]


@router.get("/reports/{key}", response_model=ReportOut)
def show_report(key: str, actor: CurrentPrincipal, db: DbDep, start: date | None = None, end: date | None = None,
                requirement_id: uuid.UUID | None = None, client_id: uuid.UUID | None = None,
                recruiter_id: uuid.UUID | None = None) -> ReportOut:
    table, p, scope = _run(db, actor, key, start, end, requirement_id, client_id, recruiter_id)
    return ReportOut(key=table.key, title=table.title, start=p.start, end=p.end, scope=_scope_note(scope),
                     columns=[ReportColumn(key=c.key, label=c.label, kind=c.kind) for c in table.columns],
                     rows=jsonable(table.rows), notes=table.notes)


@router.get("/reports/{key}/export", response_class=Response,
            responses={200: {"content": {"text/csv": {}, "application/vnd.openxmlformats-officedocument."
                                                                       "spreadsheetml.sheet": {}}}})
def export_report(key: str, actor: CurrentPrincipal, db: DbDep,
                  format: Annotated[Literal["csv", "xlsx"], Query()] = "xlsx",
                  start: date | None = None, end: date | None = None, requirement_id: uuid.UUID | None = None,
                  client_id: uuid.UUID | None = None, recruiter_id: uuid.UUID | None = None) -> Response:
    table, p, scope = _run(db, actor, key, start, end, requirement_id, client_id, recruiter_id)
    note = _scope_note(scope)
    audit.record(db, "report.exported", actor_id=actor.user_id, entity_type="report",
                 after={"report": key, "format": format, "start": p.start.isoformat(), "end": p.end.isoformat(),
                        "rows": len(table.rows)}, ip=actor.ip)
    db.commit()
    name = f"leadic-{table.key}-{p.start:%Y%m%d}-{p.end:%Y%m%d}.{format}"
    if format == "csv":
        body, media = export.to_csv(table, p, note), "text/csv; charset=utf-8"
    else:
        body = export.to_xlsx(table, p, note)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


# --- targets ----------------------------------------------------------------------------------
@router.get("/report-targets", response_model=dashboards.TargetSettings)
def get_targets(_: CanTeam, db: DbDep) -> dashboards.TargetSettings:
    return dashboards.load_targets(db)


@router.put("/report-targets", response_model=dashboards.TargetSettings)
def put_targets(body: dashboards.TargetSettings, actor: CanAssign, db: DbDep) -> dashboards.TargetSettings:
    return dashboards.save_targets(db, actor, body)
