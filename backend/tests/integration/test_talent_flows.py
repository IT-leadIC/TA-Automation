"""Candidates, privacy masking, search, resumes and the pipeline against PostgreSQL."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.modules.files.storage import LocalStorage
from app.modules.taxonomy.models import Skill, VlsiDomain
from app.workers.housekeeping import purge_orphan_files
from tests.integration.conftest import revoke, sign_in

pytestmark = pytest.mark.integration

MANAGER, RAVI, SANA = "meera.manager@leadic.example", "ravi.recruiter@leadic.example", "sana.recruiter@leadic.example"


@pytest.fixture
def people(make_user) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return {
        "manager": make_user(MANAGER, "manager", name="Meera Manager"),
        "ravi": make_user(RAVI, "recruiter", name="Ravi Recruiter"),
        "sana": make_user(SANA, "recruiter", name="Sana Recruiter"),
    }


def _skill(db: DbSession, name: str) -> str:
    return str(db.scalars(select(Skill.id).where(Skill.name == name)).one())


def _domain(db: DbSession, code: str) -> str:
    return str(db.scalars(select(VlsiDomain.id).where(VlsiDomain.code == code)).one())


def _candidate(client: TestClient, db: DbSession, **extra: Any) -> dict[str, Any]:
    body = {
        "full_name": "Priya Sharma", "primary_email": "Priya.Sharma@Gmail.com", "primary_phone": "98765 43210",
        "linkedin_url": "https://www.linkedin.com/in/priya-sharma-123/", "current_location": "Bengaluru",
        "total_exp_years": 6, "relevant_exp_years": 5, "current_employer": "Acme Semi",
        "current_title": "Senior STA Engineer", "domain_id": _domain(db, "physical-design"),
        "current_ctc": 2400000, "expected_ctc": 3000000, "notice_days": 60, "availability": "serving_notice",
        "skills": [{"skill_id": _skill(db, "PrimeTime"), "years": 5}, {"skill_id": _skill(db, "Tcl")}],
        "employments": [{"employer": "Acme Semi", "title": "STA Engineer", "start_date": "2019-07-01"}],
        "educations": [{"degree": "M.Tech", "specialisation": "VLSI", "grad_year": 2019}],
        "source": {"source": "naukri", "external_id": "NK-998877"},
        **extra,
    }
    r = client.post("/api/v1/candidates", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _active_requirement(client: TestClient, db: DbSession, recruiter_id: str) -> dict[str, Any]:
    acme = client.post("/api/v1/clients", json={"name": f"Client {recruiter_id[:6]}"}).json()
    req = client.post("/api/v1/requirements", json={
        "title": "STA Lead", "client_id": acme["id"], "domain_id": _domain(db, "physical-design"),
        "exp_min": 5, "exp_max": 10,
        "skills": [{"skill_id": _skill(db, "PrimeTime"), "importance": "mandatory"}]}).json()
    client.post(f"/api/v1/requirements/{req['id']}/assignments", json={"recruiter_id": recruiter_id})
    active = client.post(f"/api/v1/requirements/{req['id']}/status", json={"status": "active"})
    assert active.status_code == 200, active.text
    return active.json()


# --- create and duplicates -------------------------------------------------------------------
def test_create_normalises_and_blocks_exact_duplicates(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    c = _candidate(client, db)
    assert c["code"] == "CAN-000001"
    assert c["primary_email"] == "priya.sharma@gmail.com"
    assert c["primary_phone"] == "+919876543210"
    assert c["linkedin_url"] == "https://www.linkedin.com/in/priya-sharma-123"
    assert c["owner_name"] == "Ravi Recruiter" and c["access"]["basis"] == "owner"

    same_email = client.post("/api/v1/candidates", json={"full_name": "P. Sharma", "primary_email": "PRIYA.SHARMA@gmail.com"})
    assert same_email.status_code == 409 and same_email.json()["matches"][0]["code"] == "CAN-000001"
    same_li = client.post("/api/v1/candidates", json={"full_name": "Priya S",
                                                      "linkedin_url": "in.linkedin.com/in/Priya-Sharma-123"})
    assert same_li.status_code == 409

    same_phone = client.post("/api/v1/candidates", json={"full_name": "Another Person", "primary_phone": "+91 98765 43210"})
    assert same_phone.status_code == 409 and same_phone.json()["phone_only"] is True
    confirmed = client.post("/api/v1/candidates", json={"full_name": "Another Person", "primary_phone": "+919876543210",
                                                        "allow_phone_match": True})
    assert confirmed.status_code == 201  # shared numbers exist; Phase 5 will flag it for review

    live = client.get("/api/v1/candidates/check-duplicates", params={"email": "priya.sharma@GMAIL.com"}).json()
    assert [m["kind"] for m in live] == ["email"]


# --- privacy ---------------------------------------------------------------------------------
def test_recruiters_see_every_contact_but_not_ctc(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    c = _candidate(client, db)
    sign_in(client, SANA)  # not the owner, not assigned: contact by default (Q6), CTC still hidden
    seen = client.get(f"/api/v1/candidates/{c['id']}").json()
    assert seen["access"] == {"contact": True, "compensation": False, "basis": "permission"}
    assert seen["primary_email"] == "priya.sharma@gmail.com" and seen["current_ctc"] is None


def test_contact_and_ctc_are_masked_outside_ownership(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    revoke(db, "recruiter", "candidate.view_contact")  # an administrator chose the stricter rule
    sign_in(client, RAVI)
    c = _candidate(client, db)
    up = client.post(f"/api/v1/candidates/{c['id']}/resumes",
                     files={"file": ("cv.txt", b"Priya Sharma priya.sharma@gmail.com STA PrimeTime", "text/plain")})
    resume_id = up.json()["resume"]["id"]

    sign_in(client, SANA)  # not the owner, not assigned
    seen = client.get(f"/api/v1/candidates/{c['id']}").json()
    assert seen["access"] == {"contact": False, "compensation": False, "basis": "masked"}
    assert seen["primary_email"].endswith("@gmail.com") and "priya.sharma" not in seen["primary_email"]
    assert seen["primary_phone"] == "+91 ••••• ••210" and seen["linkedin_url"] is None
    assert seen["current_ctc"] is None and seen["expected_ctc"] is None
    listed = client.get("/api/v1/candidates", params={"q": "Priya"}).json()["items"][0]
    assert listed["contact_masked"] is True and "priya.sharma" not in (listed["primary_email"] or "")
    # The resume contains the contact details, so it is not downloadable while masked.
    assert client.get(f"/api/v1/candidates/{c['id']}/resumes/{resume_id}/download").status_code == 403
    # Cannot overwrite what you cannot see.
    edit = client.patch(f"/api/v1/candidates/{c['id']}", json={"version": seen["version"], "primary_phone": "9000000000"})
    assert edit.status_code == 403

    assert client.post(f"/api/v1/candidates/{c['id']}/reveal", json={"reason": "x"}).status_code == 422
    revealed = client.post(f"/api/v1/candidates/{c['id']}/reveal", json={"reason": "Calling about a new DV role"}).json()
    assert revealed["primary_email"] == "priya.sharma@gmail.com" and revealed["access"]["basis"] == "revealed"
    assert revealed["current_ctc"] is None  # a reveal never includes compensation
    assert client.get(f"/api/v1/candidates/{c['id']}/resumes/{resume_id}/download").status_code == 200

    sign_in(client, MANAGER)
    full = client.get(f"/api/v1/candidates/{c['id']}").json()
    assert full["access"]["basis"] == "permission" and full["current_ctc"] == "2400000"
    audit = client.get("/api/v1/admin/audit", params={"action": "candidate.contact_revealed"})
    assert audit.status_code == 403  # managers do not read the audit log; admins do


def test_assigned_recruiters_see_contact_for_their_pipeline(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    c = _candidate(client, db)
    sign_in(client, MANAGER)
    req = _active_requirement(client, db, str(people["sana"].id))
    added = client.post(f"/api/v1/requirements/{req['id']}/applications", json={"candidate_id": c["id"]})
    assert added.status_code == 201, added.text
    assert added.json()["recruiter_name"] == "Sana Recruiter"  # added on the assigned recruiter's behalf

    sign_in(client, SANA)
    seen = client.get(f"/api/v1/candidates/{c['id']}").json()
    assert seen["access"]["basis"] == "assigned" and seen["current_ctc"] == "2400000"


# --- search ----------------------------------------------------------------------------------
def test_search_by_text_skills_filters_and_identifiers(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    priya = _candidate(client, db)
    client.post(f"/api/v1/candidates/{priya['id']}/resumes",
                files={"file": ("cv.txt", b"Tapeout signoff at 5nm with RedHawk IR analysis", "text/plain")})
    dv = _candidate(client, db, full_name="Arjun Verification", primary_email="arjun@example.com",
                    primary_phone="9123456780", linkedin_url=None, current_title="DV Engineer",
                    domain_id=_domain(db, "design-verification"), total_exp_years=3, relevant_exp_years=3,
                    notice_days=15, availability="immediate",
                    skills=[{"skill_id": _skill(db, "UVM")}, {"skill_id": _skill(db, "SystemVerilog")}],
                    source={"source": "linkedin"})

    def ids(**params: Any) -> list[str]:
        r = client.get("/api/v1/candidates", params=params)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["items"]]

    assert ids(q="RedHawk") == [priya["id"]]                        # resume text
    assert ids(q="primetime") == [priya["id"]]                      # skill name
    assert ids(q="pt") == [priya["id"]]                             # skill alias
    assert ids(q='"dv engineer"') == [dv["id"]]                     # phrase
    assert ids(q="engineer -dv") == [priya["id"]]                   # exclusion
    assert ids(q="arj") == [dv["id"]]                               # partial name
    assert ids(q="+91 91234 56780") == [dv["id"]]                   # phone in any format
    assert ids(q="can-000001") == [priya["id"]]                     # candidate code
    assert ids(skill=[_skill(db, "UVM"), _skill(db, "SystemVerilog")]) == [dv["id"]]  # all of
    assert ids(skill=[_skill(db, "UVM"), _skill(db, "PrimeTime")]) == []
    assert ids(exp_min=5) == [priya["id"]]
    assert ids(max_notice_days=30) == [dv["id"]]
    assert ids(availability=["immediate"], source="linkedin") == [dv["id"]]
    assert set(ids(location="bengal")) == {priya["id"], dv["id"]}


# --- resumes ---------------------------------------------------------------------------------
def test_resume_versions_and_contact_suggestions(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    preview = client.post("/api/v1/candidates/resume-preview",
                          files={"file": ("cv.txt", b"Kiran Rao\nkiran.rao@example.com | +91 99887 76655\n", "")})
    assert preview.status_code == 200
    assert preview.json()["suggestions"] == {"emails": ["kiran.rao@example.com"], "phones": ["+919988776655"],
                                             "linkedin_urls": []}
    c = _candidate(client, db)
    for text in (b"version one", b"version two"):
        assert client.post(f"/api/v1/candidates/{c['id']}/resumes", files={"file": ("cv.txt", text, "")}).status_code == 201
    versions = client.get(f"/api/v1/candidates/{c['id']}/resumes").json()
    assert [(v["version"], v["is_current"]) for v in versions] == [(2, True), (1, False)]
    bad = client.post(f"/api/v1/candidates/{c['id']}/resumes", files={"file": ("cv.pdf", b"MZ\x90\x00", "")})
    assert bad.status_code == 422


# --- pipeline ----------------------------------------------------------------------------------
def test_pipeline_rules(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, MANAGER)
    req = _active_requirement(client, db, str(people["ravi"].id))
    draft_client = client.post("/api/v1/clients", json={"name": "Drafty Ltd"}).json()
    draft = client.post("/api/v1/requirements", json={"title": "Draft Role", "client_id": draft_client["id"]}).json()

    sign_in(client, RAVI)
    c = _candidate(client, db)
    assert client.post(f"/api/v1/requirements/{draft['id']}/applications",
                       json={"candidate_id": c["id"]}).status_code == 404  # not assigned: invisible
    app = client.post(f"/api/v1/requirements/{req['id']}/applications",
                      json={"candidate_id": c["id"], "origin": "sourced"}).json()
    assert app["stage"]["code"] == "new" and app["recruiter_name"] == "Ravi Recruiter"
    dup = client.post(f"/api/v1/requirements/{req['id']}/applications", json={"candidate_id": c["id"]})
    assert dup.status_code == 409

    move = lambda stage, reason=None: client.post(  # noqa: E731
        f"/api/v1/applications/{app['id']}/stage", json={"stage": stage, "reason": reason})
    assert move("contacted").status_code == 200
    assert move("contacted").status_code == 409                    # already there
    assert move("not_interested").status_code == 422               # closing needs a reason
    assert move("manager_approval").status_code == 200             # recruiter requests approval
    assert move("client_submitted").status_code == 403             # only an approver submits
    assert move("no_such_stage").status_code == 404

    sign_in(client, MANAGER)
    assert move("client_submitted").status_code == 200
    history = client.get(f"/api/v1/applications/{app['id']}/history").json()
    assert [h["to_stage"] for h in history] == ["New candidate", "Contacted", "Manager approval", "Client submitted"]

    sign_in(client, SANA)  # not on this requirement
    assert client.get(f"/api/v1/applications/{app['id']}/history").status_code == 404
    across = client.get(f"/api/v1/candidates/{c['id']}/applications").json()
    assert across[0]["requirement_code"] == req["code"] and across[0]["requirement_visible"] is False
    assert across[0]["stage"]["code"] == "client_submitted"  # rediscovery: past status is shown


# --- consent and housekeeping -------------------------------------------------------------------
def test_withdrawing_all_recruitment_consent_sets_do_not_contact(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    c = _candidate(client, db)
    r = client.post(f"/api/v1/candidates/{c['id']}/consents",
                    json={"purpose": "recruitment", "channel": "any", "state": "withdrawn",
                          "evidence": "Asked by phone not to be contacted"})
    assert r.status_code == 201
    assert client.get(f"/api/v1/candidates/{c['id']}").json()["do_not_contact"] is True


def test_orphan_files_are_removed_after_grace_period(db: DbSession, storage: LocalStorage) -> None:
    import os
    import time

    key = storage.put(b"left behind by a failed upload", ".txt")
    assert purge_orphan_files(db, storage) == 0  # too recent
    path = os.path.join(storage._root, key)
    old = time.time() - 2 * 24 * 3600
    os.utime(path, (old, old))
    assert purge_orphan_files(db, storage) == 1
    assert not os.path.exists(path)
