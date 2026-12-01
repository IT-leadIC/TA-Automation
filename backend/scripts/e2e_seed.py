"""Seed a DISPOSABLE database for the browser (Playwright) tests.

Creates a recruiter, a manager with two-step verification already set up (recovery codes from
E2E_RECOVERY_CODES), a client and an active requirement assigned to the recruiter. Run after the
migrations:

    E2E_SEED_CONFIRM=yes python scripts/e2e_seed.py

Refuses to run in production or against a database whose name does not end in "_e2e" or "_test".
"""

from __future__ import annotations

import os
import sys

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session as DbSession

from app.core.config import Environment, get_settings
from app.core.crypto import SecretBox
from app.core.db import get_engine
from app.main import create_app
from app.modules.identity import mfa, passwords
from app.modules.identity.bootstrap import sync_permissions_and_roles
from app.modules.identity.models import MfaRecoveryCode, Role, User
from app.modules.pipeline.stages import sync_stages
from app.modules.taxonomy.models import Skill, VlsiDomain
from app.modules.taxonomy.service import sync_reference_data

PASSWORD = os.environ.get("E2E_PASSWORD", "Tiger-Lantern-Sail-7")
RECRUITER = os.environ.get("E2E_RECRUITER_EMAIL", "ravi.recruiter@leadic.example")
MANAGER = os.environ.get("E2E_MANAGER_EMAIL", "meera.manager@leadic.example")
CODES = [c.strip() for c in os.environ.get("E2E_RECOVERY_CODES", "").split(",") if c.strip()]


def _guard() -> None:
    s = get_settings()
    name = make_url(s.database_url).database or ""
    if os.environ.get("E2E_SEED_CONFIRM") != "yes" or s.app_env is Environment.PRODUCTION \
            or not name.endswith(("_e2e", "_test")):
        sys.exit("Refusing: set E2E_SEED_CONFIRM=yes and use a disposable *_e2e or *_test database.")
    if len(CODES) < 2:
        sys.exit("Set E2E_RECOVERY_CODES to at least two comma-separated codes (one is used here).")


def _user(db: DbSession, email: str, role: str, name: str) -> User:
    u = db.scalar(select(User).where(User.email == email))
    if u is None:
        u = User(email=email, full_name=name, password_hash=passwords.hash_password(PASSWORD),
                 roles=[db.scalars(select(Role).where(Role.code == role)).one()])
        db.add(u)
        db.flush()
    return u


def main() -> int:
    _guard()
    settings = get_settings()
    with DbSession(get_engine()) as db:
        sync_permissions_and_roles(db)
        sync_reference_data(db)
        sync_stages(db)
        ravi = _user(db, RECRUITER, "recruiter", "Ravi Recruiter")
        meera = _user(db, MANAGER, "manager", "Meera Manager")
        if not meera.mfa_enabled:
            meera.mfa_secret_enc = SecretBox(settings.encryption_keyring).encrypt(
                mfa.new_secret(), context=f"user.mfa:{meera.id}")
            meera.mfa_enabled = True
            for code in CODES:
                db.add(MfaRecoveryCode(user_id=meera.id, code_hash=mfa.hash_recovery_code(code)))
        db.commit()
        domain = str(db.scalars(select(VlsiDomain.id).where(VlsiDomain.code == "physical-design")).one())
        skill = str(db.scalars(select(Skill.id).where(Skill.name == "PrimeTime")).one())
        ravi_id = str(ravi.id)

    # The rest goes through the API, as the manager would do it (uses the first recovery code).
    with TestClient(create_app(), base_url=settings.base_url) as c:
        c.get("/api/v1/auth/csrf")
        c.headers["X-CSRF-Token"] = c.cookies["lr_csrf"]
        assert c.post("/api/v1/auth/login", json={"email": MANAGER, "password": PASSWORD}).status_code == 200
        c.headers["X-CSRF-Token"] = c.cookies["lr_csrf"]
        r = c.post("/api/v1/auth/mfa/verify", json={"recovery_code": CODES[0]})
        if r.status_code != 200:
            sys.exit(f"Manager sign-in failed: {r.text}")
        client = c.post("/api/v1/clients", json={"name": "Acme Silicon"}).json()
        req = c.post("/api/v1/requirements", json={
            "title": "Senior STA Engineer", "client_id": client["id"], "exp_min": 4, "exp_max": 8,
            "domain_id": domain, "skills": [{"skill_id": skill, "importance": "mandatory"}]}).json()
        c.post(f"/api/v1/requirements/{req['id']}/assignments", json={"recruiter_id": ravi_id, "is_lead": True})
        done = c.post(f"/api/v1/requirements/{req['id']}/status", json={"status": "active"})
        if done.status_code != 200:
            sys.exit(f"Could not activate the requirement: {done.text}")
    print(f"E2E data ready: {RECRUITER}, {MANAGER} (two-step verification set up), requirement {req['code']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
