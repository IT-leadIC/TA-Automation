"""Notifications against PostgreSQL: events reach the right people, choices and settings are respected,
approved email is sent, and the reminder scan is idempotent."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession

from app.core.clock import utcnow
from app.core.mailer import MemoryMailer
from app.modules.comms.models import Communication
from app.modules.notifications import reminders, service
from app.modules.notifications.models import Notification
from app.modules.pipeline.models import CandidateApplication
from app.modules.requirements.models import JobRequirement
from tests.integration.conftest import sign_in
from tests.integration.test_hiring_flows import ADMIN, MANAGER, RAVI, build_setup

pytestmark = pytest.mark.integration


@pytest.fixture
def world(make_user, client: TestClient, db: DbSession) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return build_setup(make_user, client, db)


def _titles(db: DbSession, user_id: Any, type_: str | None = None) -> list[str]:
    db.expire_all()
    stmt = select(Notification.title).where(Notification.user_id == user_id)
    if type_:
        stmt = stmt.where(Notification.type == type_)
    return list(db.scalars(stmt.order_by(Notification.created_at)))


def test_events_reach_the_right_people(client: TestClient, world: dict[str, Any], db: DbSession,
                                       mailer: MemoryMailer) -> None:
    u = world["users"]
    # The manager assigned Ravi while setting up the requirement.
    assert _titles(db, u["ravi"].id, "requirement.assigned") == [
        f"New assignment: Senior STA Engineer ({world['req']['code']})"]

    sign_in(client, RAVI)
    req = client.post(f"/api/v1/applications/{world['app']['id']}/shortlist", json={"note": "Strong STA"}).json()
    for approver in ("manager", "admin"):
        assert _titles(db, u[approver].id, "approval") == ["Shortlist needs your approval: Kiran Rao for "
                                                           "Senior STA Engineer"]
    assert _titles(db, u["ravi"].id, "approval") == []  # never told about their own request

    sign_in(client, MANAGER)
    client.post(f"/api/v1/approvals/{req['id']}/decide", json={"approve": True})
    assert _titles(db, u["ravi"].id, "approval") == ["Shortlist approved: Kiran Rao for Senior STA Engineer"]

    # In the app: the list, the unread count, read one, read all.
    sign_in(client, RAVI)
    mine = client.get("/api/v1/notifications").json()
    assert mine["unread"] == 2 and mine["items"][0]["link"].startswith(f"/requirements/{world['req']['id']}")
    client.post(f"/api/v1/notifications/{mine['items'][0]['id']}/read")
    assert client.get("/api/v1/notifications/unread").json() == {"unread": 1}
    client.post("/api/v1/notifications/read-all")
    assert client.get("/api/v1/notifications?unread_only=true").json()["items"] == []
    other = _titles(db, u["manager"].id)
    assert other  # nobody can read someone else's notice
    managers = db.scalars(select(Notification.id).where(Notification.user_id == u["manager"].id)).first()
    assert client.post(f"/api/v1/notifications/{managers}/read").status_code == 404

    # Email: "Manager approval" is approved for email by default; assignments are in-app only.
    assert service.send_emails(db, mailer) == 3  # two approvers + Ravi's decision
    assert sorted(m.to for m in mailer.outbox) == sorted([ADMIN, MANAGER, RAVI])
    text = next(m.text for m in mailer.outbox if m.to == RAVI)
    assert "Shortlist approved" in text and "/requirements/" in text and "kiran@example.com" not in text
    assert service.send_emails(db, mailer) == 0  # sent once


def test_choices_and_settings_are_respected(client: TestClient, world: dict[str, Any], db: DbSession) -> None:
    u = world["users"]
    sign_in(client, RAVI)
    prefs = client.get("/api/v1/notifications/preferences").json()
    assert {p["code"] for p in prefs} >= {"approval", "integration.failure", "requirement.deadline"}
    approval = next(p for p in prefs if p["code"] == "approval")
    assert approval["email_allowed"] is True and approval["in_app"] is True
    client.put("/api/v1/notifications/preferences", json=[{"code": "approval", "in_app": False, "email": False}])
    assert client.put("/api/v1/notifications/preferences",
                      json=[{"code": "made.up", "in_app": True, "email": True}]).status_code == 404

    def tell(key: str) -> int:
        n = service.notify(db, "approval", [u["ravi"].id], title="Test", key=key)
        db.commit()
        return n

    db.expire_all()
    assert tell("t1") == 0  # Ravi switched both off

    # Recruiters cannot change the organisation's settings; an administrator can.
    assert client.get("/api/v1/admin/notifications").status_code == 403
    sign_in(client, ADMIN)
    current = client.get("/api/v1/admin/notifications").json()
    assert len(current["types"]) == 12
    settings = current["settings"]
    settings["types"]["requirement.assigned"] = {"enabled": False, "email": False}
    settings["idle_days"] = 5
    saved = client.put("/api/v1/admin/notifications", json=settings)
    assert saved.status_code == 200 and saved.json()["settings"]["idle_days"] == 5
    assert client.put("/api/v1/admin/notifications", json={"types": {"nope": {"enabled": True}}}).status_code == 422
    db.expire_all()
    assert service.notify(db, "requirement.assigned", [u["manager"].id], title="x", key="t2") == 0
    db.rollback()

    # The same key never notifies the same person twice.
    assert service.notify(db, "client.feedback", [u["manager"].id], title="x", key="t3") == 1
    assert service.notify(db, "client.feedback", [u["manager"].id], title="x", key="t3") == 0
    db.commit()


def test_reminder_scan(client: TestClient, world: dict[str, Any], db: DbSession) -> None:
    u, app_id = world["users"], world["app"]["id"]
    sign_in(client, RAVI)
    starts = utcnow() + timedelta(hours=2)
    iv = client.post(f"/api/v1/applications/{app_id}/interviews", json={
        "round_type": "technical", "mode": "video", "starts_at": starts.isoformat(), "duration_minutes": 60,
        "location": "https://meet.example.com/r1", "send_invite": False,
        "interviewers": [{"user_id": str(u["manager"].id)}]}).json()
    assert _titles(db, u["manager"].id, "interview.scheduled") == [
        "You are interviewing: Kiran Rao for Senior STA Engineer"]

    # Before the interview: both people are reminded, and a reminder draft waits in Ravi's Messages.
    s = service.load_settings(db)
    first = reminders.upcoming_interviews(db, utcnow(), s)
    assert first == 3  # manager, Ravi, and Ravi's "reminder ready" note
    assert reminders.upcoming_interviews(db, utcnow(), s) == 0  # idempotent
    db.expire_all()
    draft = db.scalars(select(Communication).where(Communication.purpose == "follow_up")).one()
    assert draft.status == "draft" and draft.created_by == u["ravi"].id and "Senior STA Engineer" in draft.body
    assert "{{" not in draft.body  # every placeholder was filled

    # A day after it ended without feedback: the interviewer and the organiser are told once.
    later = starts + timedelta(hours=27)
    assert reminders.feedback_pending(db, later, s) == 2
    assert reminders.feedback_pending(db, later, s) == 0
    assert "Feedback pending" in _titles(db, u["manager"].id, "interview.feedback_pending")[0]
    assert iv["interview"]["round_no"] == 1

    # Deadline close: the assigned recruiter and the requirement's creator.
    today = date.today()  # noqa: DTZ011
    db.execute(update(JobRequirement).values(deadline=today + timedelta(days=1)))
    db.commit()
    assert reminders.deadlines(db, today, s) == 2
    assert reminders.deadlines(db, today, s) == 0

    # Candidates idle at a recruiter step: one daily note for the recruiter who owns them.
    other = client.post("/api/v1/candidates", json={"full_name": "Meena S"}).json()
    client.post(f"/api/v1/requirements/{world['req']['id']}/applications", json={"candidate_id": other["id"]})
    db.execute(update(CandidateApplication).values(stage_changed_at=utcnow() - timedelta(days=10)))
    db.commit()
    assert reminders.idle_candidates(db, utcnow(), today, s) == 1  # Meena; Kiran is at the interview step
    assert reminders.idle_candidates(db, utcnow(), today, s) == 0
    assert _titles(db, u["ravi"].id, "candidate.awaiting_action") == ["1 candidate waiting for you"]

    # The full scan runs every rule and never fails as a whole.
    assert set(reminders.scan(db)) >= {"interviews", "feedback", "client_feedback", "offers", "joining"}
