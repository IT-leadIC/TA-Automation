"""Security and data protection against PostgreSQL: custom roles, two-step verification for everyone,
data-subject requests with export and erasure, and the retention workflow."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession

from app.core.clock import utcnow
from app.modules.comms.models import Communication
from app.modules.files.storage import LocalStorage
from app.modules.identity.models import AuditLog
from app.modules.notifications.models import Notification
from app.modules.talent.models import Candidate, CandidateConsent, CandidateResume
from tests.integration.conftest import PASSWORD, sign_in

pytestmark = pytest.mark.integration

ADMIN, MANAGER = "asha.admin@leadic.example", "meera.manager@leadic.example"
RAVI, SANA = "ravi.recruiter@leadic.example", "sana.sourcer@leadic.example"


@pytest.fixture
def people(make_user) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return {"admin": make_user(ADMIN, "admin", name="Asha Admin"),
            "manager": make_user(MANAGER, "manager", name="Meera Manager"),
            "ravi": make_user(RAVI, "recruiter", name="Ravi Recruiter"),
            "sana": make_user(SANA, "recruiter", name="Sana Sourcer")}


def _candidate(client: TestClient, **extra: Any) -> dict[str, Any]:
    body = {"full_name": "Priya Sharma", "primary_email": "priya.sharma@gmail.com", "primary_phone": "9876543210",
            "current_title": "STA Engineer", **extra}
    r = client.post("/api/v1/candidates", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_custom_roles(client: TestClient, people: dict[str, Any]) -> None:
    sign_in(client, RAVI)
    assert client.post("/api/v1/admin/roles", json={"code": "sourcer", "name": "Sourcer"}).status_code == 403

    sign_in(client, ADMIN)
    made = client.post("/api/v1/admin/roles", json={"code": "sourcer", "name": "Sourcer",
                                                    "permissions": ["candidate.view", "sourcing.run"]})
    assert made.status_code == 201, made.text
    assert client.post("/api/v1/admin/roles", json={"code": "Bad Code", "name": "x"}).status_code == 422
    assert client.post("/api/v1/admin/roles", json={"code": "spy", "name": "Spy",
                                                    "permissions": ["everything.view"]}).status_code == 422
    assert client.patch("/api/v1/admin/roles/admin", json={"permissions": []}).status_code == 409
    assert client.delete("/api/v1/admin/roles/recruiter").status_code == 409

    # Sana moves to the new role: she can search candidates but no longer sees requirements.
    r = client.patch(f"/api/v1/admin/users/{people['sana'].id}", json={"roles": ["sourcer"]})
    assert r.status_code == 200, r.text
    assert client.delete("/api/v1/admin/roles/sourcer").status_code == 409  # still has a member
    sign_in(client, SANA)
    me = client.get("/api/v1/auth/me").json()
    assert set(me["permissions"]) == {"candidate.view", "sourcing.run"}
    assert client.get("/api/v1/requirements").json()["items"] == []  # no requirement access: nothing listed
    assert client.get("/api/v1/admin/users").status_code == 403

    # A change applies on her next request, without signing in again.
    sign_in(client, ADMIN)
    client.patch("/api/v1/admin/roles/sourcer", json={"permissions": ["candidate.view"]})
    sign_in(client, SANA)
    assert "sourcing.run" not in client.get("/api/v1/auth/me").json()["permissions"]


def test_two_step_verification_for_everyone(client: TestClient, people: dict[str, Any]) -> None:
    client.post("/api/v1/auth/login", json={"email": RAVI, "password": PASSWORD})
    assert client.get("/api/v1/auth/me").json()["stage"] == "active"  # optional for recruiters by default

    sign_in(client, ADMIN)
    s = client.get("/api/v1/admin/security").json()
    assert client.put("/api/v1/admin/security", json={**s, "mfa_for_everyone": True}).status_code == 200
    client.cookies.clear()
    client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = client.cookies["lr_csrf"]
    r = client.post("/api/v1/auth/login", json={"email": RAVI, "password": PASSWORD})
    assert r.json()["stage"] == "mfa_enrol"


def test_access_and_erasure_requests(client: TestClient, people: dict[str, Any], db: DbSession,
                                     storage: LocalStorage) -> None:
    sign_in(client, RAVI)
    c = _candidate(client)
    client.post(f"/api/v1/candidates/{c['id']}/resumes", files={"file": ("cv.txt", b"Priya Sharma STA", "text/plain")})
    client.post(f"/api/v1/candidates/{c['id']}/notes", json={"body": "Prefers Bengaluru"})

    sign_in(client, MANAGER)
    assert client.get("/api/v1/privacy/requests").status_code == 403  # privacy work is for administrators

    sign_in(client, ADMIN)
    access = client.post("/api/v1/privacy/requests", json={"candidate_id": c["id"], "kind": "access",
                                                           "channel": "email to careers@"}).json()
    assert access["status"] == "open" and access["candidate_name"] == "Priya Sharma"
    data = client.get(f"/api/v1/privacy/candidates/{c['id']}/export")
    assert data.status_code == 200 and "attachment" in data.headers["content-disposition"]
    body = data.json()
    assert body["profile"]["primary_email"] == "priya.sharma@gmail.com" and body["notes"][0]["body"] == "Prefers Bengaluru"
    assert client.patch(f"/api/v1/privacy/requests/{access['id']}", json={"status": "completed"}).status_code == 422
    done = client.patch(f"/api/v1/privacy/requests/{access['id']}",
                        json={"status": "completed", "outcome": "Sent the export by email"}).json()
    assert done["status"] == "completed" and done["closed_at"]

    db.add(Notification(user_id=people["ravi"].id, type="approval", title="Shortlist approved: Priya Sharma for X",
                        dedupe_key="t"))
    db.commit()
    file_key = db.scalars(select(CandidateResume)).one()
    erase = client.post("/api/v1/privacy/requests", json={"candidate_id": c["id"], "kind": "erasure",
                                                          "channel": "phone"}).json()
    assert client.post(f"/api/v1/privacy/requests/{access['id']}/erase").status_code == 409  # wrong kind
    out = client.post(f"/api/v1/privacy/requests/{erase['id']}/erase")
    assert out.status_code == 200, out.text
    assert out.json()["status"] == "completed"

    db.expire_all()
    gone = db.get(Candidate, c["id"])
    assert gone is not None and gone.status == "anonymised" and gone.full_name.startswith("Anonymised candidate")
    assert gone.primary_email is None and gone.primary_phone is None and gone.do_not_contact is True
    assert db.scalars(select(CandidateResume)).all() == []
    assert file_key is not None
    assert db.scalars(select(Notification.title)).one() == f"Shortlist approved: candidate {c['code']} for X"
    assert db.scalars(select(AuditLog).where(AuditLog.action == "candidate.anonymised")).one()
    assert client.post(f"/api/v1/privacy/requests/{erase['id']}/erase").status_code == 409  # closed


def test_retention_workflow(client: TestClient, people: dict[str, Any], db: DbSession) -> None:
    sign_in(client, RAVI)
    old = _candidate(client)
    fresh = _candidate(client, full_name="Arjun Rao", primary_email="arjun@example.com", primary_phone="9123456780")
    long_ago = utcnow() - timedelta(days=800)
    db.execute(update(Candidate).where(Candidate.id == old["id"]).values(created_at=long_ago, updated_at=long_ago))
    db.execute(update(CandidateConsent).values(recorded_at=long_ago))
    db.commit()

    sign_in(client, ADMIN)
    assert client.post("/api/v1/privacy/retention/renewals").status_code == 409  # switched off until LeadIC decides
    s = client.get("/api/v1/admin/security").json()
    client.put("/api/v1/admin/security", json={**s, "retention_enabled": True})
    preview = client.get("/api/v1/privacy/retention").json()
    assert preview["renewal_due"] == 1 and preview["renewal_sample"][0]["code"] == old["code"]
    assert fresh["code"] not in {r["code"] for r in preview["renewal_sample"]}

    asked = client.post("/api/v1/privacy/retention/renewals").json()
    assert asked["asked"] == 1
    db.expire_all()
    msg = db.scalars(select(Communication).where(Communication.bulk_batch_id == asked["batch_id"])).one()
    assert msg.status == "pending_approval"  # a manager approves the batch, as for any bulk email
    again = client.get("/api/v1/privacy/retention").json()
    assert again["renewal_due"] == 0 and again["anonymise_due"] == 0  # waiting for the grace period

    db.execute(update(Candidate).where(Candidate.id == old["id"])
               .values(retention_notice_at=utcnow() - timedelta(days=40), updated_at=Candidate.updated_at))
    db.commit()
    due = client.get("/api/v1/privacy/retention").json()
    assert due["anonymise_due"] == 1
    assert client.post("/api/v1/privacy/retention/anonymise", json={"expected": 5}).status_code == 409
    assert client.post("/api/v1/privacy/retention/anonymise", json={"expected": 1}).json() == {"anonymised": 1}
    db.expire_all()
    assert db.get(Candidate, old["id"]).status == "anonymised"  # type: ignore[union-attr]
    assert db.get(Candidate, fresh["id"]).status == "active"  # type: ignore[union-attr]


def test_audit_export(client: TestClient, people: dict[str, Any]) -> None:
    sign_in(client, ADMIN)
    today = utcnow().date().isoformat()
    r = client.get("/api/v1/admin/audit/export", params={"start": today, "end": today})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    text = r.content.decode("utf-8-sig")
    assert text.startswith("at,actor,action") and "auth.login_password_ok" in text
    sign_in(client, MANAGER)
    assert client.get("/api/v1/admin/audit/export", params={"start": today, "end": today}).status_code == 403
