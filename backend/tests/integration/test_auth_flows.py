"""End-to-end identity journeys against PostgreSQL."""

from __future__ import annotations

import re

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session as DbSession

from app.core.mailer import MemoryMailer
from app.modules.identity.models import AuditLog, Session, User
from tests.integration.conftest import PASSWORD

pytestmark = pytest.mark.integration


def _login(client: TestClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    if r.status_code == 200:
        client.headers["X-CSRF-Token"] = client.cookies["lr_csrf"]  # rotated at login
    # HTTP status last: problem+json bodies carry their own numeric "status" field.
    return {**(r.json() if r.content else {}), "status": str(r.status_code)}


def _actions(db: DbSession) -> list[str]:
    db.expire_all()
    return list(db.scalars(select(AuditLog.action).order_by(AuditLog.id)))


def test_recruiter_signs_in_without_mfa_and_signs_out(client: TestClient, make_user, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    make_user("recruiter@leadic.example", "recruiter")
    assert _login(client, "Recruiter@LeadIC.example")["stage"] == "active"  # email is case-insensitive
    me = client.get("/api/v1/auth/me").json()
    assert "candidate.view" in me["permissions"]
    assert client.get("/api/v1/admin/users").status_code == 403
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401
    assert _actions(db) == ["auth.login_password_ok", "auth.logout"]


def test_wrong_password_and_unknown_user_look_identical(client: TestClient, make_user) -> None:  # type: ignore[no-untyped-def]
    make_user("someone@leadic.example", "recruiter")
    a = client.post("/api/v1/auth/login", json={"email": "someone@leadic.example", "password": "wrong-Password-1"})
    b = client.post("/api/v1/auth/login", json={"email": "nobody@leadic.example", "password": "wrong-Password-1"})
    assert a.status_code == b.status_code == 401
    assert a.json()["title"] == b.json()["title"]


def test_account_locks_after_five_failures(client: TestClient, make_user, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    user = make_user("locked@leadic.example", "recruiter")
    for _ in range(5):
        assert _login(client, "locked@leadic.example", "Wrong-Password-99")["status"] == "401"
    # The correct password is refused while locked.
    assert _login(client, "locked@leadic.example")["status"] == "401"
    db.refresh(user)
    assert user.locked_until is not None


def test_admin_must_enrol_mfa_then_verify_on_next_login(client: TestClient, make_user, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    make_user("admin@leadic.example", "admin")
    assert _login(client, "admin@leadic.example")["stage"] == "mfa_enrol"
    assert client.get("/api/v1/admin/users").status_code == 401  # not until MFA is set up

    start = client.post("/api/v1/auth/mfa/enrol/start").json()
    secret = start["secret"]
    assert start["otpauth_uri"].startswith("otpauth://totp/")
    confirm = client.post("/api/v1/auth/mfa/enrol/confirm", json={"code": pyotp.TOTP(secret).now()}).json()
    assert confirm["stage"] == "active"
    recovery_codes = confirm["recovery_codes"]
    assert len(recovery_codes) == 10
    assert client.get("/api/v1/admin/users").status_code == 200

    client.post("/api/v1/auth/logout")
    assert _login(client, "admin@leadic.example")["stage"] == "mfa_pending"
    pending_cookie = client.cookies["lr_session"]
    # The same TOTP code was already used at enrolment: replay is refused.
    assert client.post("/api/v1/auth/mfa/verify", json={"code": pyotp.TOTP(secret).now()}).status_code == 401
    # A recovery code works once.
    r = client.post("/api/v1/auth/mfa/verify", json={"recovery_code": recovery_codes[0]})
    assert r.json()["stage"] == "active"
    assert client.cookies["lr_session"] != pending_cookie  # token rotated after MFA (no fixation)
    assert client.get("/api/v1/admin/users").status_code == 200

    stored = db.scalar(select(User.mfa_secret_enc).where(User.email == "admin@leadic.example"))
    assert stored is not None and secret.encode() not in stored  # encrypted at rest


def test_password_reset_is_single_use_and_signs_out_everywhere(
    client: TestClient, make_user, mailer: MemoryMailer, db: DbSession,  # type: ignore[no-untyped-def]
) -> None:
    make_user("reset@leadic.example", "recruiter")
    _login(client, "reset@leadic.example")
    assert client.post("/api/v1/auth/password/forgot", json={"email": "reset@leadic.example"}).status_code == 202
    assert client.post("/api/v1/auth/password/forgot", json={"email": "ghost@leadic.example"}).status_code == 202
    assert len(mailer.outbox) == 1  # nothing was sent for the unknown address
    token = re.search(r"#token=([\w-]+)", mailer.outbox[0].text).group(1)  # type: ignore[union-attr]

    weak = client.post("/api/v1/auth/password/reset", json={"token": token, "new_password": "password1234"})
    assert weak.status_code == 422 and weak.json()["code"] == "weak_password"
    ok = client.post("/api/v1/auth/password/reset", json={"token": token, "new_password": "Orbit-Canyon-Plaza-31"})
    assert ok.status_code == 204
    again = client.post("/api/v1/auth/password/reset", json={"token": token, "new_password": "Another-Orbit-Plaza-5"})
    assert again.status_code == 400

    assert client.get("/api/v1/auth/me").status_code == 401  # old session revoked
    assert _login(client, "reset@leadic.example", "Orbit-Canyon-Plaza-31")["stage"] == "active"


def test_admin_invites_user_who_sets_password(
    client: TestClient, make_user, mailer: MemoryMailer, db: DbSession,  # type: ignore[no-untyped-def]
) -> None:
    make_user("boss@leadic.example", "admin")
    # Administrators must enrol MFA before they can manage users.
    _login(client, "boss@leadic.example")
    secret = client.post("/api/v1/auth/mfa/enrol/start").json()["secret"]
    client.post("/api/v1/auth/mfa/enrol/confirm", json={"code": pyotp.TOTP(secret).now()})

    r = client.post("/api/v1/admin/users", json={"email": "New.Recruiter@leadic.example", "full_name": "New Recruiter",
                                                 "roles": ["recruiter"]})
    assert r.status_code == 201
    assert r.json()["invited_pending"] is True
    assert client.post("/api/v1/admin/users", json={"email": "new.recruiter@leadic.example", "full_name": "Dup",
                                                    "roles": ["recruiter"]}).status_code == 409
    token = re.search(r"#token=([\w-]+)", mailer.outbox[-1].text).group(1)  # type: ignore[union-attr]
    assert client.post("/api/v1/auth/password/reset",
                       json={"token": token, "new_password": "Granite-Willow-Ferry-8"}).status_code == 204
    assert "user.created" in _actions(db)


def test_last_admin_cannot_be_removed(client: TestClient, make_user, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    admin = make_user("only.admin@leadic.example", "admin")
    _login(client, "only.admin@leadic.example")
    secret = client.post("/api/v1/auth/mfa/enrol/start").json()["secret"]
    client.post("/api/v1/auth/mfa/enrol/confirm", json={"code": pyotp.TOTP(secret).now()})
    r = client.patch(f"/api/v1/admin/users/{admin.id}", json={"roles": ["manager"]})
    assert r.status_code == 409 and r.json()["code"] == "last_admin"


def test_deactivated_user_is_signed_out_immediately(client: TestClient, make_user, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    user = make_user("leaver@leadic.example", "recruiter")
    _login(client, "leaver@leadic.example")
    user.is_active = False
    db.commit()
    assert client.get("/api/v1/auth/me").status_code == 401


def test_audit_log_rejects_update_and_delete(db: DbSession, make_user) -> None:  # type: ignore[no-untyped-def]
    make_user("x@leadic.example", "recruiter")
    db.execute(text("INSERT INTO audit_logs (id, action) VALUES (gen_random_uuid(), 'test.event')"))
    db.commit()
    for stmt in ("UPDATE audit_logs SET action = 'tampered'", "DELETE FROM audit_logs"):
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(text(stmt))
        db.rollback()


def test_expired_session_is_rejected(client: TestClient, make_user, db: DbSession) -> None:  # type: ignore[no-untyped-def]
    make_user("idle@leadic.example", "recruiter")
    _login(client, "idle@leadic.example")
    db.execute(text("UPDATE sessions SET last_seen_at = now() - interval '31 minutes'"))
    db.commit()
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 401
    db.expire_all()
    assert db.scalar(select(Session.revoked_reason)) == "expired"
