"""The hiring journey against PostgreSQL: screening, shortlist approval, client submission, interviews,
feedback, offer approval, joining; plus the board's bulk actions."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.modules.comms.transport import MemoryTransport
from app.modules.taxonomy.models import Skill, VlsiDomain
from tests.integration.conftest import sign_in

pytestmark = pytest.mark.integration

ADMIN, MANAGER, RAVI = "asha.admin@leadic.example", "meera.manager@leadic.example", "ravi.recruiter@leadic.example"


@pytest.fixture
def setup(make_user, client: TestClient, db: DbSession) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return build_setup(make_user, client, db)


def build_setup(make_user, client: TestClient, db: DbSession) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    """A manager's active requirement, Ravi assigned, and one candidate in its pipeline."""
    users = {"admin": make_user(ADMIN, "admin", name="Asha Admin"),
             "manager": make_user(MANAGER, "manager", name="Meera Manager"),
             "ravi": make_user(RAVI, "recruiter", name="Ravi Recruiter")}
    sign_in(client, ADMIN)
    client.put("/api/v1/admin/messaging", json={"quiet_start": "00:00", "quiet_end": "00:00",
                                                 "daily_email_limit": 150, "approval_purposes": []})
    sign_in(client, MANAGER)
    cl = client.post("/api/v1/clients", json={"name": "Acme Silicon"}).json()
    contact = client.post(f"/api/v1/clients/{cl['id']}/contacts", json={
        "name": "Priya Hiring", "email": "priya@acme.example", "is_primary": True}).json()
    req = client.post("/api/v1/requirements", json={
        "title": "Senior STA Engineer", "client_id": cl["id"], "exp_min": 4, "exp_max": 8,
        "domain_id": _id(db, VlsiDomain, code="physical-design"),
        "skills": [{"skill_id": _id(db, Skill, name="PrimeTime"), "importance": "mandatory"}]}).json()
    client.post(f"/api/v1/requirements/{req['id']}/assignments", json={"recruiter_id": str(users["ravi"].id)})
    assert client.post(f"/api/v1/requirements/{req['id']}/status", json={"status": "active"}).status_code == 200

    sign_in(client, RAVI)
    c = client.post("/api/v1/candidates", json={"full_name": "Kiran Rao", "primary_email": "kiran@example.com",
                                                "primary_phone": "9876543210", "current_title": "STA Engineer",
                                                "total_exp_years": 6, "current_ctc": 1800000,
                                                "expected_ctc": 2400000}).json()
    client.post(f"/api/v1/candidates/{c['id']}/resumes", files={"file": ("cv.txt", b"Kiran Rao STA PrimeTime", "")})
    app = client.post(f"/api/v1/requirements/{req['id']}/applications",
                      json={"candidate_id": c["id"], "origin": "sourced"}).json()
    return {"users": users, "req": req, "candidate": c, "app": app, "contact": contact}


def _id(db: DbSession, model: Any, **where: Any) -> str:
    return str(db.scalars(select(model.id).filter_by(**where)).one())


def _overview(client: TestClient, app_id: str) -> dict[str, Any]:
    r = client.get(f"/api/v1/applications/{app_id}/overview")
    assert r.status_code == 200, r.text
    return r.json()


def test_full_hiring_journey(client: TestClient, setup, transport: MemoryTransport) -> None:  # type: ignore[no-untyped-def]
    app_id = setup["app"]["id"]
    sign_in(client, RAVI)

    # Screening: questions come from the requirement; the recruiter records answers and a decision.
    qs = client.post(f"/api/v1/applications/{app_id}/screening/questions").json()["questions"]
    assert any("notice period" in q.lower() for q in qs)
    assert not any(w in " ".join(qs).lower() for w in ("age", "married", "religion"))
    s = client.post(f"/api/v1/applications/{app_id}/screenings", json={
        "questions": [{"question": qs[0], "answer": "Signed off 5nm blocks"}], "rating": 4, "outcome": "proceed"})
    assert s.status_code == 201, s.text
    assert _overview(client, app_id)["stage_code"] == "initial_screening"

    # A submission needs an approved shortlist first.
    assert client.post(f"/api/v1/applications/{app_id}/submissions",
                       json={"contact_id": setup["contact"]["id"]}).status_code == 409
    req = client.post(f"/api/v1/applications/{app_id}/shortlist", json={"note": "Strong STA"}).json()
    assert req["status"] == "pending"
    assert client.post(f"/api/v1/approvals/{req['id']}/decide", json={"approve": True}).status_code == 403

    sign_in(client, MANAGER)
    inbox = client.get("/api/v1/approvals").json()
    assert [i["approval"]["kind"] for i in inbox] == ["shortlist"]
    assert client.post(f"/api/v1/approvals/{req['id']}/decide", json={"approve": True}).status_code == 200
    assert _overview(client, app_id)["shortlist_status"] == "approved"

    # Recruiter prepares the submission; a manager approves; the client gets the email and resume.
    sign_in(client, RAVI)
    prep = client.get(f"/api/v1/applications/{app_id}/submission-prep").json()
    assert "Kiran Rao" in prep["summary"] and "kiran@example.com" not in prep["summary"]  # no contact details
    assert client.post(f"/api/v1/applications/{app_id}/submissions", json={
        "contact_id": setup["contact"]["id"], "include_ctc": True}).status_code == 201  # owner can see CTC
    sub = _overview(client, app_id)["submissions"][0]
    assert client.post(f"/api/v1/submissions/{sub['id']}/submit").json()["status"] == "pending_approval"
    assert transport.sent == []

    sign_in(client, MANAGER)
    pending = [i for i in client.get("/api/v1/approvals").json() if i["approval"]["kind"] == "client_submission"]
    assert pending[0]["detail"]["contact"] == "Priya Hiring"
    client.post(f"/api/v1/approvals/{pending[0]['approval']['id']}/decide", json={"approve": True})
    _, msg = transport.sent[-1]
    assert msg["To"] == "priya@acme.example" and "Kiran Rao" in msg["Subject"]
    assert "Expected CTC: Rs 24.0 lakh" in msg.get_body(preferencelist=("plain",)).get_content()
    assert [a.get_filename() for a in msg.iter_attachments()] == ["Kiran_Rao_resume.txt"]
    assert _overview(client, app_id)["stage_code"] == "client_submitted"

    sign_in(client, RAVI)
    fb = client.post(f"/api/v1/submissions/{sub['id']}/feedback", json={"outcome": "shortlisted",
                                                                        "feedback": "Good fit"})
    assert fb.json()["status"] == "shortlisted"

    # Interview: scheduled with a calendar invitation, then rescheduled (same calendar entry, next sequence).
    iv = client.post(f"/api/v1/applications/{app_id}/interviews", json={
        "round_type": "technical", "mode": "video", "starts_at": "2026-12-10T11:00:00+05:30", "duration_minutes": 60,
        "location": "https://meet.example.com/r1", "interviewers": [{"user_id": str(setup["users"]["manager"].id)}]})
    assert iv.status_code == 201, iv.text
    body = iv.json()
    assert body["invite"]["sent"] is True and body["interview"]["round_no"] == 1
    _, invite = transport.sent[-1]
    cal = next(p for p in invite.iter_attachments() if p.get_content_type() == "text/calendar").get_content()
    uid = next(line for line in cal.splitlines() if line.startswith("UID:"))
    assert "SEQUENCE:0" in cal and "DTSTART:20261210T053000Z" in cal

    moved = client.patch(f"/api/v1/interviews/{body['interview']['id']}", json={
        "starts_at": "2026-12-11T15:00:00+05:30", "duration_minutes": 45, "send_invite": True}).json()
    assert moved["invite"]["sent"] is True
    cal2 = next(p for p in transport.sent[-1][1].iter_attachments()
                if p.get_content_type() == "text/calendar").get_content()
    assert uid in cal2 and "SEQUENCE:1" in cal2

    # The interviewer (a manager here) records feedback.
    sign_in(client, MANAGER)
    f = client.post(f"/api/v1/interviews/{body['interview']['id']}/feedback", json={
        "ratings": {"technical": 4, "communication": 5}, "recommendation": "hire", "comments": "Solid STA depth"})
    assert f.status_code == 201 and f.json()["interviewer_name"] == "Meera Manager"
    assert _overview(client, app_id)["stage_code"] == "interview_completed"

    # Offer: recruiter drafts, manager approves, recruiter releases and records acceptance, then joining.
    sign_in(client, RAVI)
    offer = client.post(f"/api/v1/applications/{app_id}/offers", json={
        "designation": "Senior STA Engineer", "offered_ctc_lakh": 23.5, "joining_date": "2027-02-01"}).json()
    assert float(offer["offered_ctc"]) == 2_350_000 and float(offer["expected_ctc"]) == 2_400_000
    assert client.post(f"/api/v1/offers/{offer['id']}/submit").json()["status"] == "pending_approval"
    assert client.post(f"/api/v1/offers/{offer['id']}/release").status_code == 409  # not approved yet

    sign_in(client, MANAGER)
    req_offer = next(i for i in client.get("/api/v1/approvals").json() if i["approval"]["kind"] == "offer")
    assert float(req_offer["detail"]["offered_ctc"]) == 2_350_000
    client.post(f"/api/v1/approvals/{req_offer['approval']['id']}/decide", json={"approve": True})

    sign_in(client, RAVI)
    assert client.post(f"/api/v1/offers/{offer['id']}/release").json()["status"] == "released"
    declined = client.post(f"/api/v1/offers/{offer['id']}/response", json={"accepted": False})
    assert declined.status_code == 422  # a reason is needed
    acc = client.post(f"/api/v1/offers/{offer['id']}/response", json={"accepted": True}).json()
    assert acc["status"] == "accepted" and acc["joining"]["status"] == "awaiting"
    client.patch(f"/api/v1/joining/{acc['joining']['id']}", json={"status": "awaiting"})
    assert _overview(client, app_id)["stage_code"] == "notice_period"
    client.patch(f"/api/v1/joining/{acc['joining']['id']}", json={"status": "joined", "joined_on": "2027-02-01"})
    final = _overview(client, app_id)
    assert final["stage_code"] == "joined"

    history = client.get(f"/api/v1/applications/{app_id}/history").json()
    assert [h["to_stage"] for h in history][-4:] == ["Offer released", "Offer accepted", "Notice period", "Joined"]


def test_approvers_act_directly_and_rejections_need_reasons(client: TestClient, setup,  # type: ignore[no-untyped-def]
                                                            transport: MemoryTransport) -> None:
    app_id = setup["app"]["id"]
    sign_in(client, RAVI)
    req = client.post(f"/api/v1/applications/{app_id}/shortlist", json={}).json()
    sign_in(client, MANAGER)
    assert client.post(f"/api/v1/approvals/{req['id']}/decide", json={"approve": False}).status_code == 422
    client.post(f"/api/v1/approvals/{req['id']}/decide", json={"approve": False, "note": "Check notice period"})
    ov = _overview(client, app_id)
    assert ov["stage_code"] == "recruiter_review" and ov["shortlist_status"] == "rejected"

    # A manager holds the approval right: their own shortlist and submission go straight through.
    again = client.post(f"/api/v1/applications/{app_id}/shortlist", json={}).json()
    assert again["status"] == "approved" and again["decided_by_name"] == "Meera Manager"
    created = client.post(f"/api/v1/applications/{app_id}/submissions", json={"delivery": "manual"}).json()
    sent = client.post(f"/api/v1/submissions/{created['id']}/submit").json()
    assert sent["status"] == "submitted" and transport.sent == []  # portal submission: recorded, not emailed


def test_board_bulk_actions(client: TestClient, setup, transport: MemoryTransport, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    req_id = setup["req"]["id"]
    sign_in(client, RAVI)
    other = client.post("/api/v1/candidates", json={"full_name": "Meena S", "primary_email": "meena@example.com",
                                                    "do_not_contact": True}).json()
    app2 = client.post(f"/api/v1/requirements/{req_id}/applications", json={"candidate_id": other["id"]}).json()
    ids = [setup["app"]["id"], app2["id"]]

    moved = client.post(f"/api/v1/requirements/{req_id}/applications/bulk-stage",
                        json={"application_ids": ids, "stage": "contacted"}).json()
    assert set(moved.values()) == {"moved"}

    sent = client.post(f"/api/v1/requirements/{req_id}/bulk-message", json={
        "application_ids": ids, "subject": "{{requirement.title}} at LeadIC", "body": "Hi {{candidate.first_name}}"}
    ).json()
    assert sent["results"][setup["app"]["id"]] == "waiting for approval"
    assert "do not contact" in sent["results"][app2["id"]]
    assert transport.sent == []  # bulk messages always wait for a manager

    sign_in(client, MANAGER)
    out = client.post(f"/api/v1/communications/batches/{sent['batch_id']}/approve").json()
    assert out == {"approved": 1, "skipped": {}}
    assert transport.sent[0][1]["Subject"] == "Senior STA Engineer at LeadIC"
