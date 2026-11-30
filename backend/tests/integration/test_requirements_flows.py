"""Clients, requirements, assignments, scoping and JD uploads against PostgreSQL."""

from __future__ import annotations

import re
from typing import Any

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.modules.taxonomy.models import Skill, VlsiDomain
from tests.integration.conftest import PASSWORD

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _recovery_codes() -> dict[str, list[str]]:
    """Recovery codes per user, saved at MFA enrolment, for signing in again within a test."""
    _RECOVERY.clear()
    return _RECOVERY


_RECOVERY: dict[str, list[str]] = {}


def sign_in(client: TestClient, email: str) -> None:
    """Sign in as the given user, completing MFA when the role requires it (managers, admins):
    enrolment the first time, then a saved one-time recovery code (a TOTP code from the same
    30-second window would be rejected as a replay)."""
    client.cookies.clear()
    client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = client.cookies["lr_csrf"]
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = client.cookies["lr_csrf"]
    stage = r.json()["stage"]
    if stage == "mfa_enrol":
        secret = client.post("/api/v1/auth/mfa/enrol/start").json()["secret"]
        done = client.post("/api/v1/auth/mfa/enrol/confirm", json={"code": pyotp.TOTP(secret).now()})
        assert done.json()["stage"] == "active", done.text
        _RECOVERY[email] = done.json()["recovery_codes"]
    elif stage == "mfa_pending":
        done = client.post("/api/v1/auth/mfa/verify", json={"recovery_code": _RECOVERY[email].pop()})
        assert done.json()["stage"] == "active", done.text
    assert client.get("/api/v1/auth/me").json()["stage"] == "active"


@pytest.fixture
def people(make_user) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return {
        "manager": make_user("meera.manager@leadic.example", "manager", name="Meera Manager"),
        "ravi": make_user("ravi.recruiter@leadic.example", "recruiter", name="Ravi Recruiter"),
        "sana": make_user("sana.recruiter@leadic.example", "recruiter", name="Sana Recruiter"),
        "gone": make_user("left.company@leadic.example", "recruiter", name="Former Recruiter", active=False),
    }


def _domain(db: DbSession, code: str) -> VlsiDomain:
    return db.scalars(select(VlsiDomain).where(VlsiDomain.code == code)).one()


def _skill(db: DbSession, name: str) -> Skill:
    return db.scalars(select(Skill).where(Skill.name == name)).one()


def _client(client: TestClient, name: str = "Acme Silicon") -> dict[str, Any]:
    r = client.post("/api/v1/clients", json={"name": name, "industry": "Semiconductors", "location": "Bengaluru"})
    assert r.status_code == 201, r.text
    return r.json()


def _draft(client: TestClient, db: DbSession, client_id: str, **extra: Any) -> dict[str, Any]:
    pd, sta = _domain(db, "physical-design"), _domain(db, "sta")
    body = {
        "title": "Senior STA Engineer", "client_id": client_id, "priority": "high",
        "domain_id": str(pd.id), "subdomain_id": str(sta.id), "exp_min": 4, "exp_max": 8,
        "locations": ["Bengaluru", " Hyderabad ", "Bengaluru"], "vacancies": 2,
        "skills": [
            {"skill_id": str(_skill(db, "PrimeTime").id), "importance": "mandatory", "min_years": 3},
            {"skill_id": str(_skill(db, "Tcl").id), "importance": "preferred"},
        ],
        **extra,
    }
    r = client.post("/api/v1/requirements", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# --- clients ---------------------------------------------------------------------------
def test_client_names_are_unique_and_edits_detect_conflicts(client: TestClient, people) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, "meera.manager@leadic.example")
    acme = _client(client)
    assert acme["code"] == "CLI-0001"
    assert client.post("/api/v1/clients", json={"name": "ACME silicon"}).status_code == 409

    ok = client.patch(f"/api/v1/clients/{acme['id']}", json={"version": 1, "location": "Hyderabad"})
    assert ok.status_code == 200 and ok.json()["version"] == 2
    stale = client.patch(f"/api/v1/clients/{acme['id']}", json={"version": 1, "location": "Chennai"})
    assert stale.status_code == 409 and stale.json()["code"] == "edit_conflict"

    contact = client.post(f"/api/v1/clients/{acme['id']}/contacts",
                          json={"name": "Hiring Lead", "email": "hiring@acme.example", "is_primary": True})
    assert contact.status_code == 201
    bad = client.post(f"/api/v1/clients/{acme['id']}/contacts", json={"name": "X Y", "phone": "<script>"})
    assert bad.status_code == 422


def test_recruiters_cannot_manage_clients_or_requirements(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, "ravi.recruiter@leadic.example")
    assert client.post("/api/v1/clients", json={"name": "Shadow Corp"}).status_code == 403
    assert client.get("/api/v1/clients").status_code == 200  # read-only access
    assert client.post("/api/v1/requirements", json={"title": "x"}).status_code in (403, 422)


# --- requirement lifecycle -------------------------------------------------------------
def test_requirement_lifecycle_with_history(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, "meera.manager@leadic.example")
    acme = _client(client)
    req = _draft(client, db, acme["id"])
    assert re.fullmatch(r"REQ-\d{4}-0001", req["code"])
    assert req["status"] == "draft"
    assert req["locations"] == ["Bengaluru", "Hyderabad"]
    assert [s["importance"] for s in req["skills"]] == ["mandatory", "preferred"]

    # Activation lists what is missing.
    r = client.post(f"/api/v1/requirements/{req['id']}/status", json={"status": "active"})
    assert r.status_code == 422 and "Assign at least one recruiter." in r.json()["problems"]

    # Assignable users: active people who can work on requirements; never inactive ones.
    names = {u["full_name"] for u in client.get("/api/v1/requirements/assignable-users").json()}
    assert {"Ravi Recruiter", "Sana Recruiter"} <= names and "Former Recruiter" not in names

    r = client.post(f"/api/v1/requirements/{req['id']}/assignments",
                    json={"recruiter_id": str(people["ravi"].id), "is_lead": True, "sourcing_target": 40})
    assert r.status_code == 201
    dup = client.post(f"/api/v1/requirements/{req['id']}/assignments", json={"recruiter_id": str(people["ravi"].id)})
    assert dup.status_code == 409
    inactive = client.post(f"/api/v1/requirements/{req['id']}/assignments",
                           json={"recruiter_id": str(people["gone"].id)})
    assert inactive.status_code == 422

    active = client.post(f"/api/v1/requirements/{req['id']}/status", json={"status": "active"}).json()
    assert active["status"] == "active" and active["activated_at"]

    # Holding, closing and reopening need a reason; cancelled is final.
    assert client.post(f"/api/v1/requirements/{req['id']}/status", json={"status": "on_hold"}).status_code == 422
    client.post(f"/api/v1/requirements/{req['id']}/status", json={"status": "on_hold", "reason": "Client paused"})
    client.post(f"/api/v1/requirements/{req['id']}/status", json={"status": "closed", "reason": "Filled"})
    assert client.patch(f"/api/v1/requirements/{req['id']}",
                        json={"version": 99, "title": "x" * 10}).status_code == 409
    reopened = client.post(f"/api/v1/requirements/{req['id']}/status",
                           json={"status": "active", "reason": "Second vacancy reopened"}).json()
    assert reopened["closed_at"] is None

    history = client.get(f"/api/v1/requirements/{req['id']}/history").json()
    assert [h["to_status"] for h in history] == ["draft", "active", "on_hold", "closed", "active"]
    assert history[2]["reason"] == "Client paused"


def test_live_requirement_keeps_a_recruiter_and_stays_complete(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, "meera.manager@leadic.example")
    req = _draft(client, db, _client(client)["id"])
    r = client.post(f"/api/v1/requirements/{req['id']}/assignments", json={"recruiter_id": str(people["ravi"].id)})
    assignment_id = r.json()["assignments"][0]["id"]
    req = client.post(f"/api/v1/requirements/{req['id']}/status", json={"status": "active"}).json()

    gone = client.delete(f"/api/v1/requirements/{req['id']}/assignments/{assignment_id}")
    assert gone.status_code == 409  # the only recruiter on a live requirement
    strip = client.patch(f"/api/v1/requirements/{req['id']}", json={"version": req["version"], "skills": []})
    assert strip.status_code == 422 and "mandatory skill" in strip.text


def test_subdomain_must_belong_to_domain(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, "meera.manager@leadic.example")
    acme = _client(client)
    r = client.post("/api/v1/requirements", json={
        "title": "Verification Engineer", "client_id": acme["id"],
        "domain_id": str(_domain(db, "design-verification").id), "subdomain_id": str(_domain(db, "sta").id)})
    assert r.status_code == 422 and "subdomain" in r.json()["title"].lower() + r.json().get("detail", "").lower()


# --- record scoping --------------------------------------------------------------------
def test_recruiters_see_only_their_current_requirements(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, "meera.manager@leadic.example")
    acme = _client(client)
    mine = _draft(client, db, acme["id"])
    other = _draft(client, db, acme["id"], title="RTL Design Lead")
    a = client.post(f"/api/v1/requirements/{mine['id']}/assignments", json={"recruiter_id": str(people["ravi"].id)})
    ravi_assignment = a.json()["assignments"][0]["id"]
    client.post(f"/api/v1/requirements/{mine['id']}/assignments", json={"recruiter_id": str(people["sana"].id)})
    client.post(f"/api/v1/requirements/{other['id']}/assignments", json={"recruiter_id": str(people["sana"].id)})

    sign_in(client, "ravi.recruiter@leadic.example")
    listed = client.get("/api/v1/requirements").json()
    assert [r["id"] for r in listed["items"]] == [mine["id"]] and listed["total"] == 1
    assert client.get(f"/api/v1/requirements/{mine['id']}").status_code == 200
    hidden = client.get(f"/api/v1/requirements/{other['id']}")
    assert hidden.status_code == 404  # not 403: existence is not revealed
    assert client.get(f"/api/v1/requirements/{other['id']}/history").status_code == 404
    acme_view = client.get(f"/api/v1/clients/{acme['id']}").json()
    assert [r["id"] for r in acme_view["requirements"]] == [mine["id"]]

    sign_in(client, "meera.manager@leadic.example")
    removed = client.delete(f"/api/v1/requirements/{mine['id']}/assignments/{ravi_assignment}")
    assert removed.status_code == 200, removed.text
    sign_in(client, "ravi.recruiter@leadic.example")
    assert client.get(f"/api/v1/requirements/{mine['id']}").status_code == 404  # access ends on unassignment


# --- documents -------------------------------------------------------------------------
def test_jd_upload_extracts_text_and_downloads_safely(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, "meera.manager@leadic.example")
    req = _draft(client, db, _client(client)["id"])
    jd = b"Senior STA Engineer\n\nMust have: PrimeTime, timing closure at 5nm.\n"
    up = client.post(f"/api/v1/requirements/{req['id']}/documents",
                     files={"file": ("../../STA JD.txt", jd, "application/pdf")})  # lying name and type
    assert up.status_code == 201, up.text
    body = up.json()
    assert body["applied_to_requirement"] is True
    assert body["document"]["media_type"] == "text/plain"  # detected from content
    assert body["document"]["file_name"] == "STA JD.txt"
    assert body["document"]["scan_status"] == "not_scanned"

    detail = client.get(f"/api/v1/requirements/{req['id']}").json()
    assert "PrimeTime" in detail["jd_text"] and detail["version"] == body["version"]

    # A second upload never overwrites text the manager already has.
    again = client.post(f"/api/v1/requirements/{req['id']}/documents", files={"file": ("v2.txt", b"Other text", "")})
    assert again.json()["applied_to_requirement"] is False

    doc_id = body["document"]["id"]
    dl = client.get(f"/api/v1/requirements/{req['id']}/documents/{doc_id}/download")
    assert dl.status_code == 200 and dl.content == jd
    assert dl.headers["content-disposition"].startswith("attachment;")
    assert dl.headers["x-content-type-options"] == "nosniff"

    exe = client.post(f"/api/v1/requirements/{req['id']}/documents",
                      files={"file": ("jd.pdf", b"MZ\x90\x00binary", "")})  # an .exe named .pdf
    assert exe.status_code == 422 and exe.json()["code"] == "upload_rejected"

    sign_in(client, "ravi.recruiter@leadic.example")  # not assigned: cannot even see the document
    assert client.get(f"/api/v1/requirements/{req['id']}/documents/{doc_id}/download").status_code == 404


# --- reference data --------------------------------------------------------------------
def test_skill_search_uses_aliases_and_prevents_duplicates(client: TestClient, people) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, "meera.manager@leadic.example")
    found = client.get("/api/v1/taxonomy/skills", params={"q": "icc2"}).json()
    assert [s["name"] for s in found] == ["IC Compiler II"]
    clash = client.post("/api/v1/taxonomy/skills", json={"name": "PT", "category": "tool"})
    assert clash.status_code == 409 and "PrimeTime" in clash.json()["detail"]
    new = client.post("/api/v1/taxonomy/skills", json={"name": "Cocotb", "category": "methodology",
                                                       "aliases": ["COCOTB", "python cocotb"]})
    assert new.status_code == 201 and new.json()["aliases"] == ["python cocotb"]
    domains = client.get("/api/v1/taxonomy/domains").json()
    pd = next(d for d in domains if d["code"] == "physical-design")
    assert "sta" in {s["code"] for s in pd["subdomains"]}
