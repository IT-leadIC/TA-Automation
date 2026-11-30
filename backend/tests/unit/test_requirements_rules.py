"""Phase 3 rules without a database: workflow, readiness, uploads, storage, scanning, scoping."""

from __future__ import annotations

import io
import uuid
import zipfile
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.dialects import postgresql

from app.modules.files.extract import extract_text
from app.modules.files.inspect import DOCX, PDF, TXT, UnsupportedFile, detect, safe_display_name
from app.modules.files.scanner import NotScanned, parse_reply
from app.modules.files.storage import LocalStorage
from app.modules.identity.permissions import DEFAULT_GRANTS, Role
from app.modules.identity.principal import Principal
from app.modules.requirements import rules
from app.modules.requirements.scoping import visible_requirements


# --- workflow --------------------------------------------------------------------------
@pytest.mark.parametrize(("current", "target", "allowed"), [
    ("draft", "active", True), ("draft", "on_hold", False), ("draft", "closed", False),
    ("active", "on_hold", True), ("active", "closed", True), ("active", "draft", False),
    ("on_hold", "active", True), ("closed", "active", True), ("closed", "on_hold", False),
    ("cancelled", "active", False), ("cancelled", "draft", False),
])
def test_transitions(current: str, target: str, allowed: bool) -> None:
    assert rules.can_transition(current, target) is allowed


def test_reasons_are_required_for_holds_closures_cancellations_and_reopening() -> None:
    assert rules.needs_reason("active", "on_hold")
    assert rules.needs_reason("closed", "active")
    assert rules.needs_reason("active", "cancelled")
    assert not rules.needs_reason("draft", "active")
    assert not rules.needs_reason("on_hold", "active")


def _ready(**overrides: object) -> rules.ReadinessInput:
    values: dict[str, object] = dict(client_active=True, title="DV Engineer", domain_set=True,
                                     exp_min=Decimal(3), exp_max=Decimal(6), mandatory_skills=2,
                                     active_recruiters=1, deadline=None, today=date(2026, 12, 1))
    values.update(overrides)
    return rules.ReadinessInput(**values)  # type: ignore[arg-type]


def test_complete_requirement_can_be_activated() -> None:
    assert rules.activation_problems(_ready()) == []


@pytest.mark.parametrize(("override", "message"), [
    ({"client_active": False}, "client is inactive"),
    ({"domain_set": False}, "VLSI domain"),
    ({"exp_max": None}, "experience range"),
    ({"mandatory_skills": 0}, "mandatory skill"),
    ({"active_recruiters": 0}, "recruiter"),
    ({"deadline": date(2026, 11, 30)}, "deadline is in the past"),
])
def test_incomplete_requirement_lists_what_to_fix(override: dict[str, object], message: str) -> None:
    problems = rules.activation_problems(_ready(**override))
    assert any(message in p for p in problems), problems


# --- upload detection ------------------------------------------------------------------
def _docx(extra_entries: int = 0) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
        for i in range(extra_entries):
            zf.writestr(f"word/media/{i}.bin", b"")
    return buf.getvalue()


def test_detects_by_content_not_by_name() -> None:
    assert detect(b"%PDF-1.7\n...").media_type == PDF
    assert detect(_docx()).media_type == DOCX
    assert detect("Senior STA Engineer – 5+ yrs".encode()).media_type == TXT  # noqa: RUF001 - real JDs use en dashes


@pytest.mark.parametrize(("data", "message"), [
    (b"", "empty"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "Old Word .doc"),
    (b"PK\x03\x04not really a zip", "Only Word .docx"),
    (b"MZ\x90\x00\x03\x00\x00\x00\x04\x00", "Upload a PDF"),  # Windows executable
    (b"\x89PNG\r\n\x1a\n\x00\x00", "Upload a PDF"),
])
def test_rejects_unsupported_files(data: bytes, message: str) -> None:
    with pytest.raises(UnsupportedFile, match=message):
        detect(data)


def test_rejects_zip_with_too_many_parts() -> None:
    with pytest.raises(UnsupportedFile, match="too many parts"):
        detect(_docx(extra_entries=2_001))


@pytest.mark.parametrize(("name", "expected"), [
    ("JD - Physical Design.pdf", "JD - Physical Design.pdf"),
    ("..\\..\\windows\\evil.exe", "evil.pdf"),
    ('report"; filename="x.html', "report filename=x.pdf"),
    (None, "document.pdf"),
])
def test_safe_display_name(name: str | None, expected: str) -> None:
    assert safe_display_name(name, ".pdf") == expected


def test_extracts_text_and_tidies_whitespace() -> None:
    assert extract_text(b"Role:   STA\r\n\r\n\r\n\r\nTools: PrimeTime", TXT) == "Role: STA\n\nTools: PrimeTime"
    assert extract_text(b"%PDF-1.4 broken", PDF) == ""  # failure is tolerated, never raised


# --- storage and scanning --------------------------------------------------------------
def test_local_storage_round_trip_and_rejects_traversal(tmp_path) -> None:  # type: ignore[no-untyped-def]
    storage = LocalStorage(str(tmp_path))
    key = storage.put(b"hello", ".txt")
    assert storage.get(key) == b"hello"
    assert len(key.split("/")[1]) > 64  # random 256-bit name
    for bad in ("../secret", "ab/../../x", "ab/cd/ef.txt", "..\\x", ""):
        with pytest.raises(ValueError, match="invalid storage key"):
            storage.get(bad)


@pytest.mark.parametrize(("reply", "status"), [
    ("stream: OK", "clean"),
    ("stream: Eicar-Test-Signature FOUND", "infected"),
    ("INSTREAM size limit exceeded. ERROR", "error"),
    ("", "error"),
])
def test_clamd_reply_parsing(reply: str, status: str) -> None:
    assert parse_reply(reply).status == status


def test_without_scanner_files_are_marked_not_scanned() -> None:
    assert NotScanned().scan(b"x").status == "not_scanned"


# --- record scoping --------------------------------------------------------------------
def _principal(role: Role) -> Principal:
    return Principal(user_id=uuid.uuid4(), session_id=uuid.uuid4(), email="x@leadic.example", full_name="X",
                     stage="active", roles=frozenset({role.value}), permissions=DEFAULT_GRANTS[role],
                     must_change_password=False)


def _sql(principal: Principal) -> str:
    return str(visible_requirements(principal).compile(dialect=postgresql.dialect()))


def test_managers_see_all_requirements() -> None:
    assert _sql(_principal(Role.MANAGER)) == "true"


def test_recruiters_see_only_current_assignments() -> None:
    sql = _sql(_principal(Role.RECRUITER))
    assert "EXISTS" in sql and "recruiter_id" in sql and "unassigned_at IS NULL" in sql


def test_users_without_requirement_permissions_see_nothing() -> None:
    nobody = Principal(user_id=uuid.uuid4(), session_id=uuid.uuid4(), email="x@leadic.example", full_name="X",
                       stage="active", roles=frozenset(), permissions=frozenset(), must_change_password=False)
    assert _sql(nobody) == "false"
