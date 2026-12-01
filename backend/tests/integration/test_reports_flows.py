"""Dashboards and reports against PostgreSQL: counts follow the pipeline, people see only what their
role allows, and exports are audited."""

from __future__ import annotations

import io
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.modules.identity.models import AuditLog
from tests.integration.conftest import sign_in
from tests.integration.test_hiring_flows import MANAGER, RAVI, build_setup

pytestmark = pytest.mark.integration


@pytest.fixture
def world(make_user, client: TestClient, db: DbSession) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    w = build_setup(make_user, client, db)
    # Ravi screens and shortlists the candidate; the manager approves the shortlist.
    sign_in(client, RAVI)
    app_id = w["app"]["id"]
    client.post(f"/api/v1/applications/{app_id}/screenings", json={
        "questions": [{"question": "Notice period?", "answer": "30 days"}], "rating": 4, "outcome": "proceed"})
    req = client.post(f"/api/v1/applications/{app_id}/shortlist", json={}).json()
    sign_in(client, MANAGER)
    client.post(f"/api/v1/approvals/{req['id']}/decide", json={"approve": True})
    return w


def _report(client: TestClient, key: str, **params: Any) -> dict[str, Any]:
    r = client.get(f"/api/v1/reports/{key}", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_reports_follow_the_pipeline(client: TestClient, world: dict[str, Any], db: DbSession) -> None:
    sign_in(client, MANAGER)
    assert len(client.get("/api/v1/reports").json()) == 9

    conv = {r["step"]: r for r in _report(client, "conversion")["rows"]}
    assert conv["Added to pipeline"]["count"] == 1 and conv["Screened"]["count"] == 1
    assert conv["Shortlisted"]["count"] == 1 and conv["Shortlisted"]["of_added"] == 100.0
    assert conv["Submitted to client"]["count"] == 0

    reqs = _report(client, "requirements")
    row = reqs["rows"][0]
    assert row["title"] == "Senior STA Engineer" and row["client"] == "Acme Silicon" and row["added"] == 1
    assert reqs["scope"] == "All recruiters"

    people = {r["recruiter"]: r for r in _report(client, "recruiters")["rows"]}
    assert people["Ravi Recruiter"]["shortlisted"] == 1
    assert _report(client, "clients")["rows"][0]["open_requirements"] == 1
    assert _report(client, "sources")["rows"][0]["added"] == 1
    assert _report(client, "reuse")["rows"][-1]["origin"] == "Total"
    for key in ("interviews", "offers", "duplicates"):
        _report(client, key)

    # A period before anything happened is empty; a reversed period is refused.
    assert _report(client, "conversion", start="2020-01-01", end="2020-01-31")["rows"][0]["count"] == 0
    assert client.get("/api/v1/reports/conversion", params={"start": "2026-12-02", "end": "2026-12-01"}).status_code \
        == 422
    assert client.get("/api/v1/reports/nope").status_code == 404


def test_exports_are_files_and_audited(client: TestClient, world: dict[str, Any], db: DbSession) -> None:
    sign_in(client, MANAGER)
    csv = client.get("/api/v1/reports/requirements/export", params={"format": "csv"})
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert "attachment;" in csv.headers["content-disposition"]
    text = csv.content.decode("utf-8-sig")
    assert "Requirement-wise report" in text and "Senior STA Engineer" in text
    assert "kiran@example.com" not in text  # reports never carry contact details

    xlsx = client.get("/api/v1/reports/conversion/export")
    ws = load_workbook(io.BytesIO(xlsx.content)).active
    assert ws is not None and ws["A1"].value == "Candidate conversion report"

    db.expire_all()
    logged = list(db.scalars(select(AuditLog).where(AuditLog.action == "report.exported")))
    assert {a.after["report"] for a in logged} == {"requirements", "conversion"}  # type: ignore[index]


def test_recruiters_see_their_own_work(client: TestClient, world: dict[str, Any]) -> None:
    sign_in(client, RAVI)
    mine = _report(client, "recruiters")
    assert mine["scope"] == "Your own candidates" and [r["recruiter"] for r in mine["rows"]] == ["Ravi Recruiter"]
    manager_id = str(world["users"]["manager"].id)
    assert client.get("/api/v1/reports/recruiters", params={"recruiter_id": manager_id}).status_code == 403
    assert client.get("/api/v1/dashboard/manager").status_code == 403
    assert client.get("/api/v1/dashboard/admin").status_code == 403

    me = client.get("/api/v1/dashboard/me").json()
    assert me["this_month"]["sourced"] == 1 and me["this_month"]["shortlisted"] == 1
    assert me["requirements"][0]["title"] == "Senior STA Engineer" and me["requirements"][0]["sourced"] == 1
    target = next(t for t in me["targets"] if t["key"] == "monthly_sourced")
    assert target == {"key": "monthly_sourced", "label": "Sourced this month", "done": 1, "target": 150}
    assert me["pending"]["awaiting_approval"] == 0

    # A manager sets Ravi's own targets.
    assert client.put("/api/v1/report-targets", json={}).status_code == 403
    sign_in(client, MANAGER)
    ravi = str(world["users"]["ravi"].id)
    saved = client.put("/api/v1/report-targets", json={"people": {ravi: {"monthly_sourced": 40}}})
    assert saved.status_code == 200, saved.text
    sign_in(client, RAVI)
    target = next(t for t in client.get("/api/v1/dashboard/me").json()["targets"] if t["key"] == "monthly_sourced")
    assert target["target"] == 40


def test_manager_and_admin_dashboards(client: TestClient, world: dict[str, Any]) -> None:
    sign_in(client, MANAGER)
    m = client.get("/api/v1/dashboard/manager").json()
    load = {w["recruiter"]: w for w in m["workload"]}
    assert load["Ravi Recruiter"]["requirements"] == 1 and load["Ravi Recruiter"]["open_candidates"] == 1
    assert m["requirements"][0]["sourced"] == 1 and m["funnel_30d"]["shortlisted"] == 1
    assert any(k["recruiter"] == "Ravi Recruiter" for k in m["recruiter_kpis"])

    a = client.get("/api/v1/dashboard/admin").json()  # managers hold report.view_all
    assert a["totals"]["candidates"] == 1 and a["totals"]["clients"] == 1 and a["totals"]["active_requirements"] == 1
    assert len(a["candidate_growth"]) == 12 and a["candidate_growth"][-1]["count"] == 1
    assert a["funnel_30d"]["added"] == 1 and a["duplicates"]["waiting"] == 0
