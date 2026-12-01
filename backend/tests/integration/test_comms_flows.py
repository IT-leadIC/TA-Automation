"""Candidate messaging against PostgreSQL: send, checks, approvals, replies, mailboxes, invites, manual logs."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.modules.comms import service
from app.modules.comms.models import Communication, Mailbox
from app.modules.comms.transport import MemoryTransport
from app.modules.talent.models import CandidateConsent
from tests.integration.conftest import revoke, sign_in

pytestmark = pytest.mark.integration

ADMIN, MANAGER = "asha.admin@leadic.example", "meera.manager@leadic.example"
RAVI, SITA = "ravi.recruiter@leadic.example", "sita.recruiter@leadic.example"


@pytest.fixture
def people(make_user, client: TestClient) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    out = {"admin": make_user(ADMIN, "admin", name="Asha Admin"),
           "manager": make_user(MANAGER, "manager", name="Meera Manager"),
           "ravi": make_user(RAVI, "recruiter", name="Ravi Recruiter"),
           "sita": make_user(SITA, "recruiter", name="Sita Recruiter")}
    sign_in(client, ADMIN)
    # No quiet hours in tests, so results do not depend on the time of day the suite runs.
    assert client.put("/api/v1/admin/messaging", json={"quiet_start": "00:00", "quiet_end": "00:00",
                                                       "daily_email_limit": 150, "approval_purposes": []}
                      ).status_code == 200
    return out


def _candidate(client: TestClient, **extra: Any) -> dict[str, Any]:
    r = client.post("/api/v1/candidates", json={"full_name": "Kiran Rao", "primary_email": "kiran@example.com",
                                                "primary_phone": "9876543210", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _draft(client: TestClient, cid: str, **extra: Any) -> dict[str, Any]:
    body = {"candidate_id": cid, "channel": "email", "purpose": "outreach",
            "subject": "Opportunity for {{candidate.first_name}}",
            "body": "Hi {{candidate.first_name}},\n\nAre you open to a chat?\n\n{{recruiter.name}}", **extra}
    r = client.post("/api/v1/communications", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_templates_are_managed_by_managers_and_checked(client: TestClient, people) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, MANAGER)
    t = {"name": "First outreach", "channel": "email", "purpose": "outreach", "subject": "{{requirement.title}}",
         "body": "Hi {{candidate.first_name}}"}
    assert client.post("/api/v1/message-templates", json=t).status_code == 201
    bad = client.post("/api/v1/message-templates", json={**t, "body": "Hi {{candidate.age}}"})
    assert bad.status_code == 422 and "candidate.age" in bad.json()["detail"]
    assert client.post("/api/v1/message-templates", json={**t, "subject": None}).status_code == 422
    sign_in(client, RAVI)
    assert client.post("/api/v1/message-templates", json=t).status_code == 403
    assert [x["name"] for x in client.get("/api/v1/message-templates").json()] == ["First outreach"]
    assert "candidate.first_name" in client.get("/api/v1/message-placeholders").json()


def test_send_email_through_company_mailbox(client: TestClient, people, transport: MemoryTransport,  # type: ignore[no-untyped-def]
                                            db: DbSession) -> None:
    sign_in(client, RAVI)
    c = _candidate(client)
    d = _draft(client, c["id"])
    assert d["status"] == "draft" and d["subject"] == "Opportunity for Kiran"
    assert d["body"].startswith("Hi Kiran,") and d["body"].endswith("Ravi Recruiter")

    sent = client.post(f"/api/v1/communications/{d['id']}/send")
    assert sent.status_code == 200, sent.text
    assert sent.json()["status"] == "sent"
    account, msg = transport.sent[0]
    assert msg["To"] == "kiran@example.com" and msg["Reply-To"] == RAVI  # no own mailbox: replies go to Ravi
    assert "Ravi Recruiter (LeadIC Design)" in msg["From"]
    # A sent message cannot be sent again.
    assert client.post(f"/api/v1/communications/{d['id']}/send").status_code == 409

    thread = client.get(f"/api/v1/candidates/{c['id']}/communications").json()
    assert [m["status"] for m in thread] == ["sent"]

    # The candidate replies "STOP": the reply is stored and email consent is withdrawn.
    raw = (f"From: kiran@example.com\r\nTo: {account.email}\r\nSubject: Re: Opportunity\r\n"
           f"Message-ID: <r1@example.com>\r\nIn-Reply-To: {msg['Message-ID']}\r\n\r\nSTOP\r\n").encode()
    assert service.ingest(db, raw, account.email) is not None
    assert service.ingest(db, raw, account.email) is None  # stored once
    unrelated = raw.replace(msg["Message-ID"].encode(), b"<someone-else@example.com>")
    assert service.ingest(db, unrelated, account.email) is None  # other mail is never stored
    consent = db.scalars(select(CandidateConsent)).one()
    assert (consent.channel, consent.state) == ("email", "withdrawn")
    thread = client.get(f"/api/v1/candidates/{c['id']}/communications").json()
    assert thread[0]["direction"] == "inbound" and thread[0]["opt_out"] is True

    blocked = client.post(f"/api/v1/communications/{_draft(client, c['id'])['id']}/send")
    assert blocked.status_code == 422 and "consent_withdrawn" in blocked.json()["problems"]


def test_server_side_checks_block_sending(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    dnc = _candidate(client, do_not_contact=True)
    r = client.post(f"/api/v1/communications/{_draft(client, dnc['id'])['id']}/send")
    assert r.status_code == 422 and "do_not_contact" in r.json()["problems"]

    ok = _candidate(client, primary_email="other@example.com", primary_phone="9812345678", full_name="Meena S")
    leftover = _draft(client, ok["id"], body="Hi {{candidate.first_name}}, the role is {{requirement.title}}")
    r = client.post(f"/api/v1/communications/{leftover['id']}/send")
    assert r.status_code == 422 and "placeholders" in r.json()["problems"]

    # With the stricter rule (contact permission removed from recruiters), Sita does not own the
    # candidate and is not assigned: contact details are hidden from her.
    revoke(db, "recruiter", "candidate.view_contact")
    sign_in(client, SITA)
    hidden = _draft(client, ok["id"])
    assert hidden["to_address"] is None
    p = client.post("/api/v1/communications/preview", json={"candidate_id": ok["id"], "channel": "email",
                                                             "subject": "x", "body": "y"}).json()
    assert any(x["code"] == "no_contact_access" and x["blocking"] for x in p["problems"])
    assert client.post(f"/api/v1/communications/{hidden['id']}/send").status_code == 422


def test_approval_rule_needs_a_second_person(client: TestClient, people, transport: MemoryTransport) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, ADMIN)
    client.put("/api/v1/admin/messaging", json={"quiet_start": "00:00", "quiet_end": "00:00",
                                                 "daily_email_limit": 150, "approval_purposes": ["follow_up"]})
    sign_in(client, RAVI)
    c = _candidate(client)
    d = _draft(client, c["id"], purpose="follow_up")
    assert client.post(f"/api/v1/communications/{d['id']}/send").json()["status"] == "pending_approval"
    assert transport.sent == []
    assert client.post(f"/api/v1/communications/{d['id']}/approve").status_code == 403

    sign_in(client, MANAGER)
    queue = client.get("/api/v1/communications/approvals").json()
    assert [m["id"] for m in queue] == [d["id"]]
    returned = client.post(f"/api/v1/communications/{d['id']}/reject", json={"note": "Mention the location"})
    assert returned.json()["status"] == "rejected"

    sign_in(client, RAVI)
    client.patch(f"/api/v1/communications/{d['id']}", json={"subject": "Following up", "body": "Hi Kiran, Bengaluru."})
    client.post(f"/api/v1/communications/{d['id']}/send")
    sign_in(client, MANAGER)
    approved = client.post(f"/api/v1/communications/{d['id']}/approve").json()
    assert approved["status"] == "sent" and approved["approved_by_name"] == "Meera Manager"
    assert len(transport.sent) == 1

    # Managers cannot approve their own messages.
    own = _draft(client, c["id"], purpose="follow_up")
    client.post(f"/api/v1/communications/{own['id']}/send")
    assert client.post(f"/api/v1/communications/{own['id']}/approve").status_code == 403


def test_personal_mailbox_is_used_and_replies_are_read(client: TestClient, people, transport: MemoryTransport,  # type: ignore[no-untyped-def]
                                                       db: DbSession) -> None:
    sign_in(client, RAVI)
    box = {"email": "Ravi@LeadIC.example", "display_name": "Ravi Recruiter", "smtp_host": "smtpout.secureserver.net",
           "smtp_port": 465, "smtp_security": "ssl", "imap_host": "imap.secureserver.net", "imap_port": 993,
           "username": "ravi@leadic.example"}
    assert client.put("/api/v1/me/mailbox", json=box).status_code == 422  # password needed the first time
    saved = client.put("/api/v1/me/mailbox", json={**box, "password": "app-password-123"}).json()
    assert saved["status"] == "unverified" and "password" not in saved
    stored = db.scalars(select(Mailbox)).one()
    assert b"app-password-123" not in stored.password_enc  # encrypted at rest
    assert client.post("/api/v1/me/mailbox/verify").json()["status"] == "ok"

    c = _candidate(client)
    d = _draft(client, c["id"])
    assert client.post(f"/api/v1/communications/{d['id']}/send").json()["status"] == "sent"
    account, msg = transport.sent[0]
    assert account.email == "ravi@leadic.example" and msg["Reply-To"] is None

    transport.inbox["ravi@leadic.example"] = [
        (f"From: kiran@example.com\r\nSubject: Re: hi\r\nMessage-ID: <r2@example.com>\r\n"
         f"In-Reply-To: {msg['Message-ID']}\r\n\r\nInterested, call me.\r\n").encode()]
    assert service.poll_replies(db, transport) == 1
    reply = db.scalars(select(Communication).where(Communication.direction == "inbound")).one()
    assert reply.body == "Interested, call me." and reply.candidate_id is not None

    # A failing mailbox is reported, not silently used.
    transport.fail_with = "Sending: login refused"
    assert client.post("/api/v1/me/mailbox/verify").json()["status"] == "failed"


def test_interview_invite_and_failed_send_retry(client: TestClient, people, transport: MemoryTransport,  # type: ignore[no-untyped-def]
                                                db: DbSession) -> None:
    sign_in(client, RAVI)
    c = _candidate(client)
    d = _draft(client, c["id"], purpose="outreach", subject="Interview on {{interview.date}}",
               body="Hi {{candidate.first_name}}, see you at {{interview.time}}: {{interview.link}}",
               invite={"start": "2026-12-08T10:00:00+05:30", "duration_minutes": 45,
                       "url": "https://meet.example.com/abc"})
    assert d["purpose"] == "interview_invite"
    assert d["subject"] == "Interview on Tue 08 Dec 2026"
    assert "10:00 AM IST" in d["body"] and "https://meet.example.com/abc" in d["body"]

    transport.fail_with = "Could not send: connection refused"
    failed = client.post(f"/api/v1/communications/{d['id']}/send").json()
    assert failed["status"] == "queued" and "connection refused" in failed["error"]  # retried automatically
    assert transport.sent == []

    # The scheduler retries after a delay; here the delay is skipped and the sender runs directly.
    transport.fail_with = None
    row = db.get(Communication, failed["id"])
    assert row is not None and row.attempts == 1
    row.scheduled_for = row.created_at
    db.commit()
    assert service.deliver_due(db, transport) == 1
    _, msg = transport.sent[0]
    cal = next(p for p in msg.iter_attachments() if p.get_content_type() == "text/calendar")
    text = cal.get_content()
    assert "METHOD:REQUEST" in text and "DTSTART:20261208T043000Z" in text and "DTEND:20261208T051500Z" in text
    assert "mailto:kiran@example.com" in text


def test_whatsapp_link_and_manual_logs(client: TestClient, people) -> None:  # type: ignore[no-untyped-def]
    sign_in(client, RAVI)
    c = _candidate(client)
    p = client.post("/api/v1/communications/preview", json={
        "candidate_id": c["id"], "channel": "whatsapp", "body": "Hi {{candidate.first_name}}, free to talk?"}).json()
    assert p["whatsapp_url"] == "https://wa.me/919876543210?text=Hi%20Kiran%2C%20free%20to%20talk%3F"
    assert client.post("/api/v1/communications", json={"candidate_id": c["id"], "channel": "whatsapp",
                                                       "body": "x"}).status_code == 422  # never sent by LeadIC
    logged = client.post("/api/v1/communications/log", json={"candidate_id": c["id"], "channel": "whatsapp",
                                                             "body": p["body"]})
    assert logged.status_code == 201 and logged.json()["status"] == "logged"
    call = client.post("/api/v1/communications/log", json={"candidate_id": c["id"], "channel": "phone",
                                                           "direction": "inbound", "body": "Called back, keen."})
    assert call.json()["direction"] == "inbound"

    dnc = _candidate(client, primary_email="d@example.com", primary_phone="9811111111", do_not_contact=True)
    assert client.post("/api/v1/communications/log", json={"candidate_id": dnc["id"], "channel": "linkedin",
                                                           "body": "Hi"}).status_code == 422


def test_ai_draft_uses_placeholders_and_no_candidate_data(client: TestClient, people, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    from app.modules.ai.models import AIAnalysisResult

    sign_in(client, RAVI)
    c = _candidate(client)
    r = client.post("/api/v1/communications/ai-draft", json={
        "candidate_id": c["id"], "purpose": "screening_invite", "instructions": "Kiran Rao asked for a call."})
    assert r.status_code == 200, r.text
    d = r.json()
    assert "{{candidate.first_name}}" in d["body"] and d["unknown_placeholders"] == []
    record = db.scalars(select(AIAnalysisResult).where(AIAnalysisResult.task == "message.draft")).one()
    assert record.provider == "mock" and record.prompt_version == "message.draft/v1"
