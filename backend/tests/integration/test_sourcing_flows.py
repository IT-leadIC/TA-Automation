"""Sourcing against PostgreSQL: search strings, runs, spreadsheet and resume imports, connector modes."""

from __future__ import annotations

import io
import zipfile
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.modules.dedupe.models import DuplicateReviewCase
from app.modules.sourcing.models import ImportRow
from app.modules.talent.models import Candidate, CandidateSource
from app.modules.taxonomy.models import Skill, VlsiDomain
from tests.integration.conftest import sign_in

pytestmark = pytest.mark.integration

ADMIN, MANAGER, RAVI = "asha.admin@leadic.example", "meera.manager@leadic.example", "ravi.recruiter@leadic.example"


@pytest.fixture
def people(make_user) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return {"admin": make_user(ADMIN, "admin", name="Asha Admin"),
            "manager": make_user(MANAGER, "manager", name="Meera Manager"),
            "ravi": make_user(RAVI, "recruiter", name="Ravi Recruiter")}


def _id(db: DbSession, model: Any, **where: Any) -> str:
    return str(db.scalars(select(model.id).filter_by(**where)).one())


def _requirement(client: TestClient, db: DbSession, recruiter_id: str) -> dict[str, Any]:
    cl = client.post("/api/v1/clients", json={"name": "Acme Silicon"}).json()
    req = client.post("/api/v1/requirements", json={
        "title": "Senior STA Engineer", "client_id": cl["id"], "locations": ["Bengaluru"],
        "domain_id": _id(db, VlsiDomain, code="physical-design"), "subdomain_id": _id(db, VlsiDomain, code="sta"),
        "exp_min": 4, "exp_max": 8,
        "skills": [{"skill_id": _id(db, Skill, name="PrimeTime"), "importance": "mandatory"},
                   {"skill_id": _id(db, Skill, name="Tcl"), "importance": "mandatory"}]}).json()
    client.post(f"/api/v1/requirements/{req['id']}/assignments", json={"recruiter_id": recruiter_id})
    return client.post(f"/api/v1/requirements/{req['id']}/status", json={"status": "active"}).json()


def _run_to_end(client: TestClient, import_id: str) -> dict[str, Any]:
    for _ in range(50):
        b = client.post(f"/api/v1/imports/{import_id}/process").json()
        if b["status"] != "processing":
            return b
    raise AssertionError("import did not finish")


SHEET = (
    "Candidate Name,Email ID,Mobile No.,Total Experience,Annual Salary,Notice Period,Key Skills,Current Company\n"
    "Kiran Rao,kiran@example.com,98765 43210,6 Years,18 Lacs,30 Days,\"PrimeTime, Tcl, QuantumFlux\",Acme Semi\n"
    "Existing Person,existing@example.com,,,,,Innovus,\n"
    "Phone Twin,,98765 43210,2,,,,\n"
    ",nobody@example.com,,,,,,\n"
    "Bad Contact,not-an-email,12,lots,,,,\n"
)


def test_search_strings_and_logged_runs(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, MANAGER)
    req = _requirement(client, db, str(people["ravi"].id))
    sign_in(client, RAVI)
    s = client.get(f"/api/v1/requirements/{req['id']}/sourcing/search").json()
    assert "PrimeTime" in s["boolean"] and " AND " in s["boolean"]
    assert s["filters"]["Experience"] == "4 to 8 years"
    assert [c["key"] for c in s["connectors"]] == ["naukri", "linkedin", "weekday"]

    run = client.post(f"/api/v1/requirements/{req['id']}/sourcing/runs", json={
        "source": "naukri", "query": s["boolean"], "results_found": 42, "note": "Resdex, last 3 months"})
    assert run.status_code == 201, run.text
    runs = client.get(f"/api/v1/requirements/{req['id']}/sourcing/runs").json()
    assert runs[0]["results_found"] == 42 and runs[0]["created_by_name"] == "Ravi Recruiter"


def test_spreadsheet_import_creates_attaches_flags_and_rejects(client: TestClient, people,  # type: ignore[no-untyped-def]
                                                               db: DbSession) -> None:
    sign_in(client, MANAGER)
    req = _requirement(client, db, str(people["ravi"].id))
    sign_in(client, RAVI)
    existing = client.post("/api/v1/candidates", json={"full_name": "Existing Person",
                                                       "primary_email": "existing@example.com"}).json()

    r = client.post("/api/v1/imports/spreadsheet", data={"source": "naukri", "requirement_id": req["id"]},
                    files={"file": ("naukri.csv", SHEET.encode(), "text/csv")})
    assert r.status_code == 201, r.text
    batch = r.json()
    assert batch["status"] == "pending" and batch["rows_total"] == 5
    assert batch["mapping"]["Candidate Name"] == "full_name" and batch["mapping"]["Current Company"] == "current_employer"

    # Nothing is imported without the entitlement confirmation.
    no = client.post(f"/api/v1/imports/{batch['id']}/confirm", json={"entitled": False})
    assert no.status_code == 422
    ok = client.post(f"/api/v1/imports/{batch['id']}/confirm", json={"entitled": True, "add_to_pipeline": True})
    assert ok.status_code == 200, ok.text
    done = _run_to_end(client, batch["id"])
    assert done["status"] == "done"
    c = done["counts"]
    # Kiran, the phone twin and "Bad Contact" (imported without its invalid email and mobile) are new
    # profiles; the duplicate scan may flag the twin for review.
    assert c["attached"] == 1 and c["rejected"] == 1
    assert c.get("created", 0) + c.get("flagged", 0) == 3

    rows = {r["row_number"]: r for r in client.get(f"/api/v1/imports/{batch['id']}/rows").json()}
    kiran = db.get(Candidate, rows[2]["candidate_id"])
    assert kiran is not None and kiran.current_employer == "Acme Semi" and int(kiran.current_ctc) == 1_800_000
    assert kiran.notice_days == 30 and float(kiran.total_exp_years) == 6
    assert {s.skill.name for s in kiran.skills} == {"PrimeTime", "Tcl"}          # QuantumFlux is unknown
    assert rows[2]["added_to_pipeline"] is True
    assert rows[3]["outcome"] == "attached" and rows[3]["candidate_id"] == existing["id"]
    assert "Matched" in rows[3]["message"]
    # The phone twin is created, never merged; the duplicate scan decides whether to flag it for review.
    twin = rows[4]
    assert twin["outcome"] in ("created", "flagged") and twin["candidate_id"] != kiran.id
    assert rows[5]["outcome"] == "rejected" and "No name" in rows[5]["message"]
    assert rows[6]["outcome"] in ("created", "flagged")
    assert "email ignored" in rows[6]["message"] and "mobile ignored" in rows[6]["message"]

    # Raw data is gone after processing; the source is recorded against the batch.
    assert all(r.data is None for r in db.scalars(select(ImportRow)))
    src = db.scalars(select(CandidateSource).where(CandidateSource.candidate_id == existing["id"],
                                                   CandidateSource.source == "naukri")).one()
    assert str(src.import_batch_id) == batch["id"]
    pipeline = client.get(f"/api/v1/requirements/{req['id']}/applications").json()
    assert any(a["candidate"]["id"] == str(kiran.id) and a["origin"] == "sourced" for a in pipeline)

    # The mapping is remembered for the next Naukri file.
    again = client.post("/api/v1/imports/spreadsheet", data={"source": "naukri"},
                        files={"file": ("next.csv", b"Current Company,Candidate Name\nX,Y\n", "text/csv")}).json()
    assert again["mapping"] == {"Current Company": "current_employer", "Candidate Name": "full_name"}
    assert client.post(f"/api/v1/imports/{again['id']}/cancel").json()["status"] == "cancelled"


def test_flagged_phone_twin_goes_to_duplicate_review(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    client.post("/api/v1/candidates", json={"full_name": "Kiran Rao", "primary_phone": "9876543210",
                                            "current_employer": "Acme Semi"})
    sheet = b"Name,Mobile,Company\nKiran Rao,+91 98765 43210,Acme Semi\n"
    b = client.post("/api/v1/imports/spreadsheet", data={"source": "weekday"},
                    files={"file": ("w.csv", sheet, "text/csv")}).json()
    client.post(f"/api/v1/imports/{b['id']}/confirm", json={"entitled": True})
    done = _run_to_end(client, b["id"])
    assert done["counts"] == {"flagged": 1}
    assert db.scalars(select(DuplicateReviewCase)).first() is not None
    assert db.scalar(select(Candidate).where(Candidate.status == "merged")) is None  # never merged automatically


def _zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_resume_bundle_review_names_then_import(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    bundle = _zip({
        "Meera_Nair_Resume.txt": b"Curriculum Vitae\nmeera@example.com\n5 years STA with PrimeTime",
        "unnamed.txt": b"Objective: timing closure\nphone 98111 22233",
        "photo.png": b"\x89PNG",  # not a resume: skipped
    })
    r = client.post("/api/v1/imports/resumes", data={"source": "linkedin"},
                    files=[("files", ("cvs.zip", bundle, "application/zip")),
                           ("files", ("Arun Kumar.txt", b"ARUN KUMAR\narun@example.com", "text/plain"))])
    assert r.status_code == 201, r.text
    b = r.json()
    rows = client.get(f"/api/v1/imports/{b['id']}/rows").json()
    by_file = {x["data"]["file_name"]: x for x in rows}
    assert set(by_file) == {"Meera_Nair_Resume.txt", "unnamed.txt", "Arun Kumar.txt"}
    assert by_file["Meera_Nair_Resume.txt"]["data"]["full_name"] == "Meera Nair"
    assert by_file["Meera_Nair_Resume.txt"]["data"]["email"] == "meera@example.com"
    assert by_file["Arun Kumar.txt"]["data"]["full_name"] == "Arun Kumar"
    assert by_file["unnamed.txt"]["data"]["full_name"] == ""
    # Known skills are spotted in the resume text by built-in rules, so the match score can use them.
    assert by_file["Meera_Nair_Resume.txt"]["data"]["skills"] == ["PrimeTime", "Static timing analysis"]

    # The recruiter names the unnamed resume, then imports.
    fix = client.patch(f"/api/v1/imports/{b['id']}/rows/{by_file['unnamed.txt']['id']}", json={"full_name": "Divya S"})
    assert fix.status_code == 200
    client.post(f"/api/v1/imports/{b['id']}/confirm", json={"entitled": True})
    done = _run_to_end(client, b["id"])
    assert done["counts"].get("created") == 3
    divya = db.scalars(select(Candidate).where(Candidate.full_name == "Divya S")).one()
    resumes = client.get(f"/api/v1/candidates/{divya.id}/resumes").json()
    assert len(resumes) == 1 and resumes[0]["is_current"] is True
    meera = db.scalars(select(Candidate).where(Candidate.full_name == "Meera Nair")).one()
    assert {s.skill.name for s in meera.skills} == {"PrimeTime", "Static timing analysis"}
    # Resume text is searchable straight away.
    found = client.get("/api/v1/candidates?q=timing").json()
    assert any(c["id"] == str(divya.id) for c in found["items"])


def test_skills_in_resume_text_ignore_noise(db: DbSession) -> None:
    from app.modules.sourcing.service import SkillIndex

    idx = SkillIndex(db)
    assert idx.names_in_text(
        "Timing closure with PrimeTime SI and Tcl/Tk scripts; UVM testbenches in SystemVerilog; C++ models; CDC checks"
    ) == ["C++", "Clock domain crossing (CDC)", "PrimeTime", "Static timing analysis", "SystemVerilog", "Tcl", "UVM"]
    # Two-letter abbreviations, lower-case short forms and everyday words are not taken as skills.
    assert idx.names_in_text("pt dc sv fc; skills in uvm and sta; formal scan of the shell; C grade; a cdc note") == []
    assert idx.names_in_text("Ran SKILL scripts in Virtuoso") == sorted(["SKILL", *idx.names_in_text("Virtuoso")])


def test_connector_modes_are_admin_only_and_live_is_refused(client: TestClient, people,  # type: ignore[no-untyped-def]
                                                            db: DbSession) -> None:
    sign_in(client, MANAGER)
    req = _requirement(client, db, str(people["ravi"].id))
    assert client.get("/api/v1/admin/integrations").status_code == 403

    sign_in(client, ADMIN)
    items = client.get("/api/v1/admin/integrations").json()
    assert {i["key"]: i["mode"] for i in items} == {"naukri": "assisted", "linkedin": "assisted", "weekday": "assisted"}
    live = client.put("/api/v1/admin/integrations/linkedin", json={"mode": "live"})
    assert live.status_code == 422 and "not available" in live.json()["detail"]
    assert client.put("/api/v1/admin/integrations/weekday", json={"mode": "disabled"}).status_code == 200
    assert client.put("/api/v1/admin/integrations/naukri", json={"mode": "mock"}).status_code == 200

    sign_in(client, RAVI)
    s = client.get(f"/api/v1/requirements/{req['id']}/sourcing/search").json()
    assert [c["key"] for c in s["connectors"]] == ["naukri", "linkedin"]
    off = client.post("/api/v1/imports/spreadsheet", data={"source": "weekday"},
                      files={"file": ("w.csv", b"Name\nA B\n", "text/csv")})
    assert off.status_code == 409

    mock = client.post(f"/api/v1/requirements/{req['id']}/sourcing/mock-search", json={"source": "naukri"})
    assert mock.status_code == 201, mock.text
    batch = client.get(f"/api/v1/imports/{mock.json()['import_id']}").json()
    assert batch["kind"] == "connector" and batch["rows_total"] == 5 and batch["status"] == "pending"
    client.post(f"/api/v1/imports/{batch['id']}/confirm", json={"entitled": True})
    counts = _run_to_end(client, batch["id"])["counts"]
    assert counts.get("created", 0) + counts.get("flagged", 0) == 5
    runs = client.get(f"/api/v1/requirements/{req['id']}/sourcing/runs").json()
    assert runs[0]["mode"] == "mock" and runs[0]["imported"] == counts
