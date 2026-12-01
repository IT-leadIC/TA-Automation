"""Duplicate detection, review decisions, merge and unmerge against PostgreSQL."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.modules.taxonomy.models import Skill, VlsiDomain
from tests.integration.conftest import revoke, sign_in

pytestmark = pytest.mark.integration

MANAGER, RAVI = "meera.manager@leadic.example", "ravi.recruiter@leadic.example"


@pytest.fixture
def people(make_user) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return {"manager": make_user(MANAGER, "manager", name="Meera Manager"),
            "ravi": make_user(RAVI, "recruiter", name="Ravi Recruiter")}


def _skill(db: DbSession, name: str) -> str:
    return str(db.scalars(select(Skill.id).where(Skill.name == name)).one())


def _create(client: TestClient, **body: Any) -> dict[str, Any]:
    r = client.post("/api/v1/candidates", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _pair(client: TestClient, db: DbSession) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two profiles of the same person: same phone, initial vs full name, same employer."""
    a = _create(client, full_name="Priya Sharma", primary_email="priya.sharma@gmail.com", primary_phone="9876543210",
                current_employer="Acme Semiconductors Pvt Ltd", total_exp_years=6,
                skills=[{"skill_id": _skill(db, "PrimeTime"), "years": 4}],
                employments=[{"employer": "Acme Semiconductors Pvt Ltd", "title": "STA Engineer"}],
                source={"source": "naukri", "external_id": "NK-1"})
    b = _create(client, full_name="P. Sharma", primary_email="priya.s@acme.example", primary_phone="+91 98765 43210",
                current_employer="ACME Semi", total_exp_years=6.5, allow_phone_match=True,
                skills=[{"skill_id": _skill(db, "PrimeTime"), "years": 6}, {"skill_id": _skill(db, "Tcl")}],
                employments=[{"employer": "Acme Semiconductors Pvt Ltd", "title": "STA Engineer"},
                             {"employer": "Beta Chips", "title": "Intern"}],
                source={"source": "linkedin"})
    return a, b


def test_new_duplicate_is_flagged_with_reasons(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    a, b = _pair(client, db)
    cases = client.get("/api/v1/duplicates").json()
    assert cases["total"] == 1
    case = cases["items"][0]
    assert case["classification"] == "high"
    assert {r["signal"] for r in case["reasons"]} >= {"same_phone", "name", "employer"}
    assert case["a"]["id"] == a["id"] and case["b"]["id"] == b["id"]  # a = the older profile
    assert client.get("/api/v1/duplicates/counts").json()["high"] == 1
    banner = client.get(f"/api/v1/candidates/{b['id']}/duplicates").json()
    assert len(banner["open_cases"]) == 1

    # A different person with the same name is not flagged.
    _create(client, full_name="Priya Sharma", primary_email="other.priya@example.com", current_employer="Gamma Ltd")
    assert client.get("/api/v1/duplicates").json()["total"] == 1


def test_keep_separate_is_remembered(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    a, b = _pair(client, db)
    case_id = client.get("/api/v1/duplicates").json()["items"][0]["id"]
    r = client.post(f"/api/v1/duplicates/{case_id}/decision", json={"decision": "keep_separate", "note": "Twins"})
    assert r.status_code == 200 and r.json()["status"] == "kept_separate"
    client.post(f"/api/v1/candidates/{b['id']}/scan-duplicates")
    assert client.get("/api/v1/duplicates").json()["total"] == 0  # not flagged again
    assert client.post(f"/api/v1/duplicates/{case_id}/merge", json={"master_id": a["id"]}).status_code == 403  # recruiter


def test_merge_and_unmerge_round_trip(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, MANAGER)
    a, b = _pair(client, db)
    for cand, text in ((a, b"Priya resume v1"), (b, b"Priya resume from LinkedIn")):
        client.post(f"/api/v1/candidates/{cand['id']}/resumes", files={"file": ("cv.txt", text, "")})
    client.post(f"/api/v1/candidates/{b['id']}/notes", json={"body": "Spoke on 1 Dec, interested in STA lead roles"})

    # Both profiles are in one requirement's pipeline (the conflict case); b alone in another.
    dom = str(db.scalars(select(VlsiDomain.id).where(VlsiDomain.code == "physical-design")).one())
    reqs = []
    for title in ("STA Lead", "Timing Architect"):
        cl = client.post("/api/v1/clients", json={"name": f"{title} Client"}).json()
        req = client.post("/api/v1/requirements", json={"title": title, "client_id": cl["id"], "domain_id": dom,
                                                         "exp_min": 4, "exp_max": 9, "skills": [
                                                             {"skill_id": _skill(db, "PrimeTime"), "importance": "mandatory"}]}).json()
        client.post(f"/api/v1/requirements/{req['id']}/assignments", json={"recruiter_id": str(people["ravi"].id)})
        client.post(f"/api/v1/requirements/{req['id']}/status", json={"status": "active"})
        reqs.append(req)
    for cand in (a, b):
        client.post(f"/api/v1/requirements/{reqs[0]['id']}/applications", json={"candidate_id": cand["id"]})
    client.post(f"/api/v1/requirements/{reqs[1]['id']}/applications", json={"candidate_id": b["id"]})

    case_id = client.get("/api/v1/duplicates").json()["items"][0]["id"]
    detail = client.get(f"/api/v1/duplicates/{case_id}").json()
    assert detail["b_stats"] == {"applications": 2, "resumes": 1, "notes": 1}

    merged = client.post(f"/api/v1/duplicates/{case_id}/merge", json={
        "master_id": a["id"], "field_choices": {"total_exp_years": "merged"}, "note": "Same person, two portals"})
    assert merged.status_code == 200, merged.text
    record = merged.json()
    assert len(record["conflicts"]) == 1 and record["merged_code"] == b["code"]

    master = client.get(f"/api/v1/candidates/{a['id']}").json()
    assert master["total_exp_years"] == "6.5"                                   # chosen from the merged profile
    assert master["primary_email"] == "priya.sharma@gmail.com"                   # kept from the master
    skills = {s["name"]: s["years"] for s in master["skills"]}
    assert skills == {"PrimeTime": "6.0", "Tcl": None}                           # union, higher years kept
    assert [e["employer"] for e in master["employments"]] == ["Acme Semiconductors Pvt Ltd", "Beta Chips"]
    resumes = client.get(f"/api/v1/candidates/{a['id']}/resumes").json()
    assert len(resumes) == 2 and sum(r["is_current"] for r in resumes) == 1
    assert {s["source"] for s in client.get(f"/api/v1/candidates/{a['id']}/sources").json()} == {"naukri", "linkedin"}
    assert len(client.get(f"/api/v1/candidates/{a['id']}/notes").json()) == 1
    apps = client.get(f"/api/v1/candidates/{a['id']}/applications").json()
    assert sorted(x["requirement_title"] for x in apps) == ["STA Lead", "STA Lead", "Timing Architect"]  # conflict kept

    retired = client.get(f"/api/v1/candidates/{b['id']}").json()
    assert retired["status"] == "merged" and retired["merged_into_id"] == a["id"]
    found = client.get("/api/v1/candidates", params={"q": "+91 98765 43210"}).json()["items"]
    assert [c["id"] for c in found] == [a["id"]]                                 # both phone records now point to the master
    assert client.get("/api/v1/duplicates").json()["total"] == 0

    # Unmerge puts everything back.
    sign_in(client, RAVI)
    assert client.post(f"/api/v1/merges/{record['id']}/unmerge").status_code == 403
    sign_in(client, MANAGER)
    undone = client.post(f"/api/v1/merges/{record['id']}/unmerge")
    assert undone.status_code == 200 and undone.json()["unmerged_at"]
    again = client.post(f"/api/v1/merges/{record['id']}/unmerge")
    assert again.status_code == 409

    restored_a = client.get(f"/api/v1/candidates/{a['id']}").json()
    restored_b = client.get(f"/api/v1/candidates/{b['id']}").json()
    assert restored_b["status"] == "active" and restored_b["merged_into_id"] is None
    assert restored_a["total_exp_years"] == "6.0"                                # master fields restored
    assert {s["name"] for s in restored_a["skills"]} == {"PrimeTime"}
    assert {s["name"] for s in restored_b["skills"]} == {"PrimeTime", "Tcl"}
    assert [e["employer"] for e in restored_b["employments"]] == ["Acme Semiconductors Pvt Ltd", "Beta Chips"]
    assert len(client.get(f"/api/v1/candidates/{a['id']}/resumes").json()) == 1
    b_resumes = client.get(f"/api/v1/candidates/{b['id']}/resumes").json()
    assert len(b_resumes) == 1 and b_resumes[0]["is_current"] is True
    assert len(client.get(f"/api/v1/candidates/{b['id']}/applications").json()) == 2
    assert len(client.get(f"/api/v1/candidates/{b['id']}/notes").json()) == 1
    history = client.get(f"/api/v1/candidates/{a['id']}/duplicates").json()["merges"]
    assert history[0]["unmerged_at"] is not None


def test_case_detail_masks_contact_for_recruiters(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    revoke(db, "recruiter", "candidate.view_contact")  # the stricter rule an administrator may choose
    sign_in(client, MANAGER)
    _pair(client, db)  # owned by the manager, so masked for the recruiter
    sign_in(client, RAVI)
    case_id = client.get("/api/v1/duplicates").json()["items"][0]["id"]
    detail = client.get(f"/api/v1/duplicates/{case_id}").json()
    assert detail["a"]["access"]["contact"] is False
    assert "priya.sharma" not in detail["a"]["primary_email"]
