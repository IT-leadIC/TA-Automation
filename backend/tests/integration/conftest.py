"""Integration fixtures: a real PostgreSQL migrated with Alembic.

Set TEST_DATABASE_URL to a DISPOSABLE database whose name ends in "_test", e.g.
    postgresql+psycopg://recruit:recruit@localhost:5432/leadic_recruit_test
The schema is dropped and rebuilt at the start of the run. Without the variable the whole
integration suite is skipped (unit tests still run).
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pyotp
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session as DbSession

from app.core.db import get_db
from app.core.mailer import MemoryMailer, get_mailer
from app.core.ratelimit import MemoryRateLimiter, get_rate_limiter
from app.main import create_app
from app.modules.comms.transport import MemoryTransport, get_transport
from app.modules.files.scanner import NotScanned, get_scanner
from app.modules.files.storage import LocalStorage, get_storage
from app.modules.identity import passwords
from app.modules.identity.bootstrap import sync_permissions_and_roles
from app.modules.identity.models import Permission, Role, User
from app.modules.identity.permissions import DEFAULT_GRANTS
from app.modules.pipeline.stages import sync_stages
from app.modules.taxonomy.service import sync_reference_data

BACKEND = Path(__file__).resolve().parents[2]
URL = os.environ.get("TEST_DATABASE_URL", "")

pytestmark = pytest.mark.integration


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if not URL:
        skip = pytest.mark.skip(reason="TEST_DATABASE_URL not set (needs a disposable PostgreSQL)")
        for item in items:
            if "integration" in item.nodeid:
                item.add_marker(skip)


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    db_name = make_url(URL).database or ""
    if not db_name.endswith("_test"):
        pytest.exit(f"Refusing to wipe database '{db_name}': its name must end with '_test'.", returncode=2)
    eng = create_engine(URL)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.attributes["database_url"] = URL
    command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


TABLES = (
    "mfa_recovery_codes, password_reset_tokens, sessions, user_roles, users, system_settings, "
    "requirement_status_history, requirement_documents, requirement_assignments, requirement_skills, "
    "job_requirements, stored_files, client_contacts, clients, skill_aliases, skills, vlsi_domains, "
    "candidate_notes, candidate_status_history, candidate_applications, candidate_contact_reveals, "
    "candidate_consents, candidate_educations, candidate_employments, candidate_skills, candidate_resumes, "
    "candidate_sources, candidate_identifiers, candidates, pipeline_stages, duplicate_review_cases, "
    "candidate_merge_history, ai_analysis_results, scoring_profiles, import_rows, import_batches, sourcing_runs, "
    "integration_configurations, communications, communication_templates, mailboxes, joining_records, offers, "
    "interview_feedback, interviews, client_submissions, approval_requests, candidate_screenings, notifications, "
    "notification_preferences, data_subject_requests"
)
SEQUENCES = ("client_code_seq", "requirement_code_seq", "candidate_code_seq")


def _reset_role_grants(session: DbSession) -> None:
    """Roles are not truncated between tests, so a test that changes a role's grants (``revoke``)
    must not leak into the next one: every test starts from the default grants."""
    perms = {p.code: p for p in session.scalars(select(Permission))}
    for role, codes in DEFAULT_GRANTS.items():
        r = session.scalars(select(Role).where(Role.code == role.value)).one()
        r.permissions = [perms[c] for c in sorted(codes)]
    session.commit()


@pytest.fixture
def db(engine: Engine) -> Iterator[DbSession]:
    with engine.begin() as conn:  # TRUNCATE bypasses the audit row trigger by design
        conn.execute(text(f"TRUNCATE audit_logs, {TABLES} CASCADE"))
        for seq in SEQUENCES:
            conn.execute(text(f"ALTER SEQUENCE {seq} RESTART"))
    with DbSession(engine, expire_on_commit=False) as session:
        sync_permissions_and_roles(session)
        _reset_role_grants(session)
        sync_reference_data(session)
        sync_stages(session)
        yield session


@pytest.fixture
def mailer() -> MemoryMailer:
    return MemoryMailer()


@pytest.fixture
def storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(str(tmp_path / "storage"))


@pytest.fixture
def transport() -> MemoryTransport:
    return MemoryTransport()


@pytest.fixture
def client(engine: Engine, db: DbSession, mailer: MemoryMailer, storage: LocalStorage,
           transport: MemoryTransport) -> Iterator[TestClient]:
    app = create_app()

    def test_db() -> Iterator[DbSession]:
        with DbSession(engine, expire_on_commit=False) as s:
            yield s

    limiter = MemoryRateLimiter()
    app.dependency_overrides[get_db] = test_db
    app.dependency_overrides[get_mailer] = lambda: mailer
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_scanner] = NotScanned
    app.dependency_overrides[get_transport] = lambda: transport
    with TestClient(app) as c:
        c.get("/api/v1/auth/csrf")
        c.headers["X-CSRF-Token"] = c.cookies["lr_csrf"]
        yield c


PASSWORD = "Tiger-Lantern-Sail-7"


@pytest.fixture
def make_user(db: DbSession):  # type: ignore[no-untyped-def]
    def _make(email: str, role: str, *, password: str | None = PASSWORD, active: bool = True,
              name: str = "Test Person") -> User:
        user = User(email=email, full_name=name, is_active=active,
                    password_hash=passwords.hash_password(password) if password else None,
                    roles=[db.query(Role).filter_by(code=role).one()])
        db.add(user)
        db.commit()
        return user

    return _make


def revoke(db: DbSession, role: str, code: str) -> None:
    """An administrator's customisation: remove one permission from a system role."""
    r = db.query(Role).filter_by(code=role).one()
    r.permissions = [p for p in r.permissions if p.code != code]
    db.commit()


_RECOVERY: dict[str, list[str]] = {}


@pytest.fixture(autouse=True)
def _recovery_codes() -> dict[str, list[str]]:
    """Recovery codes per user, saved at MFA enrolment, for signing in again within a test."""
    _RECOVERY.clear()
    return _RECOVERY


def sign_in(client: TestClient, email: str) -> None:
    """Sign in as the given user, completing MFA when the role requires it (managers, admins):
    enrolment the first time, then a saved one-time recovery code (a TOTP code from the same
    30-second window would be rejected as a replay)."""
    client.cookies.clear()
    client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = client.cookies["lr_csrf"]
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = client.cookies["lr_csrf"]
    stage = r.json()["stage"]
    if stage == "mfa_enrol":
        secret = client.post("/api/v1/auth/mfa/enrol/start").json()["secret"]
        done = client.post("/api/v1/auth/mfa/enrol/confirm", json={"code": pyotp.TOTP(secret).now()})
        assert done.json()["stage"] == "active", done.text
        _RECOVERY[email] = done.json()["recovery_codes"]
    elif stage == "mfa_pending":
        done = client.post("/api/v1/auth/mfa/verify", json={"recovery_code": _RECOVERY[email].pop()})
        assert done.json()["stage"] == "active", done.text
    assert client.get("/api/v1/auth/me").json()["stage"] == "active"
