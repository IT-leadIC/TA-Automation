"""AI-assisted parsing, rediscovery, explanations and AI settings against PostgreSQL (mock provider)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.modules.ai.models import AIAnalysisResult
from app.modules.taxonomy.models import Skill, VlsiDomain
from tests.integration.conftest import sign_in

pytestmark = pytest.mark.integration

ADMIN, MANAGER, RAVI = "asha.admin@leadic.example", "meera.manager@leadic.example", "ravi.recruiter@leadic.example"

JD = """Senior STA Engineer
Physical Design team, Bengaluru (hybrid). 4-8 years, 18-32 LPA.
Must have: PrimeTime, Tcl, timing closure at advanced nodes.
Good to have: Innovus, Calibre, QuantumFlux.
Send resumes to careers@acme.example or call 98765 43210."""


@pytest.fixture
def people(make_user) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return {"admin": make_user(ADMIN, "admin", name="Asha Admin"),
            "manager": make_user(MANAGER, "manager", name="Meera Manager"),
            "ravi": make_user(RAVI, "recruiter", name="Ravi Recruiter")}


def _id(db: DbSession, model: Any, **where: Any) -> str:
    return str(db.scalars(select(model.id).filter_by(**where)).one())


def _requirement(client: TestClient, db: DbSession, recruiter_id: str, **extra: Any) -> dict[str, Any]:
    cl = client.post("/api/v1/clients", json={"name": "Acme Silicon"}).json()
    req = client.post("/api/v1/requirements", json={
        "title": "Senior STA Engineer", "client_id": cl["id"], "jd_text": JD,
        "domain_id": _id(db, VlsiDomain, code="physical-design"), "subdomain_id": _id(db, VlsiDomain, code="sta"),
        "exp_min": 4, "exp_max": 8, "notice_max_days": 60,
        "skills": [{"skill_id": _id(db, Skill, name="PrimeTime"), "importance": "mandatory", "min_years": 3},
                   {"skill_id": _id(db, Skill, name="Tcl"), "importance": "mandatory"}], **extra}).json()
    client.post(f"/api/v1/requirements/{req['id']}/assignments", json={"recruiter_id": recruiter_id})
    return client.post(f"/api/v1/requirements/{req['id']}/status", json={"status": "active"}).json()


def test_jd_parsing_suggests_mapped_fields_and_records_the_call(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, MANAGER)
    cl = client.post("/api/v1/clients", json={"name": "Acme Silicon"}).json()
    req = client.post("/api/v1/requirements", json={"title": "Draft", "client_id": cl["id"], "jd_text": JD}).json()
    r = client.post(f"/api/v1/requirements/{req['id']}/ai/parse-jd")
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["ai"]["live"] is False  # built-in rules: no external call in tests
    assert {(k["name"], k["importance"]) for k in s["skills"]} == {
        ("PrimeTime", "mandatory"), ("Tcl", "mandatory"), ("Innovus", "preferred"), ("Calibre", "preferred")}
    assert s["extraction"]["exp_min_years"] == 4 and s["extraction"]["ctc_max_lakh"] == 32
    assert s["domain_id"] == _id(db, VlsiDomain, code="physical-design")
    # Suggestions only: the requirement itself is unchanged.
    assert client.get(f"/api/v1/requirements/{req['id']}").json()["skills"] == []

    record = db.scalars(select(AIAnalysisResult)).one()
    assert record.task == "jd.parse" and record.status == "success" and record.prompt_version == "jd.parse/v1"
    assert record.redactions == {"email": 1, "phone": 1}       # contact details stripped before the call
    assert len(record.input_sha256) == 32                       # a hash, never the text

    sign_in(client, RAVI)
    assert client.post(f"/api/v1/requirements/{req['id']}/ai/parse-jd").status_code in (403, 404)


def test_resume_parsing_needs_a_readable_resume(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    c = client.post("/api/v1/candidates", json={"full_name": "Kiran Rao"}).json()
    assert client.post(f"/api/v1/candidates/{c['id']}/ai/parse-resume").status_code == 404
    client.post(f"/api/v1/candidates/{c['id']}/resumes", files={"file": (
        "cv.txt", b"Kiran Rao, kiran@example.com\n6 years in STA with PrimeTime and Tcl at Acme Semi", "")})
    r = client.post(f"/api/v1/candidates/{c['id']}/ai/parse-resume").json()
    assert {k["name"] for k in r["skills"]} == {"PrimeTime", "Tcl"}
    assert r["extraction"]["total_exp_years"] == 6
    record = db.scalars(select(AIAnalysisResult).where(AIAnalysisResult.task == "resume.parse")).one()
    assert record.redactions["name"] >= 1 and record.redactions["email"] == 1


def test_rediscovery_ranks_the_database_and_flags_concerns(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, MANAGER)
    req = _requirement(client, db, str(people["ravi"].id))
    pd, sta = _id(db, VlsiDomain, code="physical-design"), _id(db, VlsiDomain, code="sta")
    pt, tcl = _id(db, Skill, name="PrimeTime"), _id(db, Skill, name="Tcl")

    def add(name: str, **body: Any) -> str:
        r = client.post("/api/v1/candidates", json={"full_name": name, **body})
        assert r.status_code == 201, r.text
        return str(r.json()["id"])

    strong = add("Strong Fit", relevant_exp_years=5, total_exp_years=6, domain_id=pd, subdomain_id=sta,
                 skills=[{"skill_id": pt, "years": 5}, {"skill_id": tcl}], notice_days=30)
    junior = add("Junior Fit", relevant_exp_years=2, total_exp_years=2, domain_id=pd,
                 skills=[{"skill_id": pt, "years": 1}], notice_days=90, availability="not_looking")
    dnc = add("Do Not Call", relevant_exp_years=5, domain_id=pd, subdomain_id=sta,
              skills=[{"skill_id": pt, "years": 4}, {"skill_id": tcl}], do_not_contact=True)
    add("Unrelated DV", domain_id=_id(db, VlsiDomain, code="design-verification"),
        skills=[{"skill_id": _id(db, Skill, name="UVM")}])  # not plausible: not considered

    m = client.get(f"/api/v1/requirements/{req['id']}/matches").json()
    order = [x["candidate_id"] for x in m["items"]]
    assert order[0] in (strong, dnc) and order[-1] == junior
    assert m["considered"] == 3 and m["weights"]["mandatory_skills"] == 40
    by = {x["candidate_id"]: x for x in m["items"]}
    assert by[strong]["score"]["overall"] == 100.0 and by[strong]["score"]["missing_mandatory"] == []
    assert set(by[junior]["flags"]) >= {"not_looking", "notice_too_long", "details_not_verified"}
    assert by[junior]["score"]["missing_mandatory"] == ["Tcl"]
    assert "do_not_contact" in by[dnc]["flags"]
    assert "primary_email" not in by[strong]  # the match list carries no contact details

    # Adding to the pipeline stores the score and removes the candidate from the matches.
    app = client.post(f"/api/v1/requirements/{req['id']}/applications",
                      json={"candidate_id": strong, "origin": "rediscovered"}).json()
    assert float(app["match_score"]) == 100.0
    assert strong not in [x["candidate_id"] for x in client.get(f"/api/v1/requirements/{req['id']}/matches").json()["items"]]

    exp = client.post(f"/api/v1/requirements/{req['id']}/matches/{junior}/explain").json()
    assert exp["recommendation"] in ("review", "weak_match") and "Tcl" in exp["explanation"]
    assert exp["ai"]["live"] is False


def test_ai_settings_and_weights_are_admin_only_and_take_effect(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, MANAGER)
    assert client.get("/api/v1/admin/ai/settings").status_code == 403
    req = _requirement(client, db, str(people["ravi"].id))

    sign_in(client, ADMIN)
    s = client.get("/api/v1/admin/ai/settings").json()
    assert s["live_provider"] is False and s["tasks"]["jd.parse"]["model"] == "claude-opus-5-5"
    s["tasks"]["jd.parse"]["enabled"] = False
    body = {"monthly_budget_usd": 25, "tasks": s["tasks"]}
    assert client.put("/api/v1/admin/ai/settings", json=body).status_code == 200
    bad = {**body, "tasks": {**s["tasks"], "jd.parse": {**s["tasks"]["jd.parse"], "model": "gpt-9"}}}
    assert client.put("/api/v1/admin/ai/settings", json=bad).status_code in (400, 422)

    sign_in(client, MANAGER)
    off = client.post(f"/api/v1/requirements/{req['id']}/ai/parse-jd")
    assert off.status_code == 409 and off.json()["code"] == "ai_disabled"

    sign_in(client, ADMIN)
    w = client.put("/api/v1/admin/scoring-profile", json={"weights": {
        "mandatory_skills": 20, "experience": 20, "domain": 40, "tools": 10, "preferred_skills": 10}}).json()
    assert w["version"] == 2
    assert client.put("/api/v1/admin/scoring-profile", json={"weights": {"domain": 1}}).status_code == 422
    usage = client.get("/api/v1/admin/ai/usage").json()
    assert usage["spent_usd"] == 0.0
