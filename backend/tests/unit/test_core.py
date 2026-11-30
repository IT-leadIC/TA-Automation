"""Core utilities: UUIDv7, encryption, configuration, log redaction, rate limiting, mail."""

from __future__ import annotations

import base64
import logging
import time
import uuid

import pytest
from fastapi import BackgroundTasks

from app.core.config import Environment, Settings, parse_encryption_keys
from app.core.crypto import DecryptionError, SecretBox
from app.core.ids import uuid7, uuid7_timestamp_ms
from app.core.logging import redact
from app.core.mailer import DeferredMailer, FileMailer, Mail, MemoryMailer, send_safely
from app.core.ratelimit import MemoryRateLimiter, RedisRateLimiter

KEY_A = base64.urlsafe_b64encode(b"A" * 32).decode()
KEY_B = base64.urlsafe_b64encode(b"B" * 32).decode()


# --- UUIDv7 ----------------------------------------------------------------------------
def test_uuid7_version_variant_and_time() -> None:
    before = time.time_ns() // 1_000_000
    value = uuid7()
    after = time.time_ns() // 1_000_000
    assert value.version == 7
    assert value.variant == uuid.RFC_4122
    assert before <= uuid7_timestamp_ms(value) <= after + 1


def test_uuid7_is_strictly_increasing_within_a_millisecond() -> None:
    ids = [uuid7() for _ in range(5000)]
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)


# --- encryption ------------------------------------------------------------------------
def test_secretbox_round_trip_and_context_binding() -> None:
    box = SecretBox({"k1": b"A" * 32})
    blob = box.encrypt("JBSWY3DPEHPK3PXP", context="user.mfa:1")
    assert b"JBSWY3DP" not in blob
    assert box.decrypt(blob, context="user.mfa:1") == "JBSWY3DPEHPK3PXP"
    with pytest.raises(DecryptionError):  # copied to another user's row
        box.decrypt(blob, context="user.mfa:2")


def test_secretbox_detects_tampering() -> None:
    box = SecretBox({"k1": b"A" * 32})
    blob = bytearray(box.encrypt("secret", context="c"))
    blob[-1] ^= 0x01
    with pytest.raises(DecryptionError):
        box.decrypt(bytes(blob), context="c")


def test_secretbox_key_rotation() -> None:
    old = SecretBox({"k1": b"A" * 32})
    blob = old.encrypt("secret", context="c")
    rotated = SecretBox({"k2": b"B" * 32, "k1": b"A" * 32})  # new key first
    assert rotated.decrypt(blob, context="c") == "secret"
    assert rotated.needs_reencrypt(blob)
    assert not rotated.needs_reencrypt(rotated.encrypt("secret", context="c"))
    with pytest.raises(DecryptionError):  # old key removed too early
        SecretBox({"k2": b"B" * 32}).decrypt(blob, context="c")


# --- configuration ---------------------------------------------------------------------
def test_parse_encryption_keys_validates() -> None:
    keys = parse_encryption_keys(f"k2:{KEY_B}, k1:{KEY_A}")
    assert list(keys) == ["k2", "k1"]
    with pytest.raises(ValueError, match="32 bytes"):
        parse_encryption_keys("k1:" + base64.urlsafe_b64encode(b"short").decode())
    with pytest.raises(ValueError, match="duplicate"):
        parse_encryption_keys(f"k1:{KEY_A},k1:{KEY_B}")
    with pytest.raises(ValueError, match="must look like"):
        parse_encryption_keys(KEY_A)  # missing id


def test_production_refuses_weak_or_missing_configuration() -> None:
    with pytest.raises(ValueError, match="SECRET_KEY") as exc:
        Settings(app_env=Environment.PRODUCTION, secret_key="short", encryption_keys="", database_url="",
                 redis_url="", base_url="http://recruit.local", smtp_host="", mail_from="")
    message = str(exc.value)
    for expected in ("SECRET_KEY", "ENCRYPTION_KEYS", "DATABASE_URL", "REDIS_URL", "https://", "SMTP_HOST",
                     "CLAMAV_HOST"):
        assert expected in message


def test_production_accepts_complete_configuration() -> None:
    s = Settings(app_env=Environment.PRODUCTION, secret_key="x" * 40, encryption_keys=f"k1:{KEY_A}",
                 database_url="postgresql+psycopg://u:p@db/x", redis_url="redis://redis:6379/0",
                 base_url="https://recruit.leadic.local/", smtp_host="smtpout.secureserver.net",
                 mail_from="careers@example.com", clamav_host="clamav")
    assert s.cookie_secure
    assert s.public_origin == "https://recruit.leadic.local"
    assert s.mfa_required_role_codes == frozenset({"admin", "manager"})


def test_secret_can_be_read_from_file(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    secret_file = tmp_path / "secret_key"
    secret_file.write_text("from-a-docker-secret-file-0123456789\n", encoding="utf-8")
    monkeypatch.setenv("SECRET_KEY", "from-env")
    monkeypatch.setenv("SECRET_KEY_FILE", str(secret_file))
    assert Settings().secret_key == "from-a-docker-secret-file-0123456789"


# --- log redaction ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "must_not_contain"),
    [
        ("login for priya.sharma@example.co.in failed", "priya.sharma"),
        ("call +91 98765 43210 later", "98765"),
        ("call 9876543210 later", "9876543210"),
        ("password=Hunter2Hunter2 sent", "Hunter2"),
        ("Authorization: Bearer abc.def", "abc.def"),
        ("open /set-password#token=SECRETTOKEN123", "SECRETTOKEN123"),
    ],
)
def test_redact_removes_personal_data_and_secrets(raw: str, must_not_contain: str) -> None:
    assert must_not_contain not in redact(raw)


def test_redact_keeps_ordinary_text() -> None:
    assert redact("GET /api/v1/auth/me 200 3.1ms") == "GET /api/v1/auth/me 200 3.1ms"


# --- rate limiting ---------------------------------------------------------------------
def test_memory_rate_limiter_counts_per_key() -> None:
    limiter = MemoryRateLimiter()
    assert all(limiter.hit("login:ip:1", limit=3, window_seconds=60) for _ in range(3))
    assert not limiter.hit("login:ip:1", limit=3, window_seconds=60)
    assert limiter.hit("login:ip:2", limit=3, window_seconds=60)


def test_redis_rate_limiter_fails_open_when_redis_is_down(caplog: pytest.LogCaptureFixture) -> None:
    limiter = RedisRateLimiter("redis://127.0.0.1:1/0")  # nothing listens on port 1
    with caplog.at_level(logging.WARNING):
        assert limiter.hit("login:ip:1", limit=1, window_seconds=60)
    assert "rate limiter unavailable" in caplog.text


# --- mail ------------------------------------------------------------------------------
def test_deferred_mailer_sends_only_after_the_response() -> None:
    inner, tasks = MemoryMailer(), BackgroundTasks()
    DeferredMailer(tasks, inner).send(Mail("a@example.com", "Hi", "Body"))
    assert inner.outbox == []
    assert len(tasks.tasks) == 1


def test_send_safely_swallows_and_logs_failures(caplog: pytest.LogCaptureFixture) -> None:
    class Broken:
        def send(self, mail: Mail) -> None:
            raise OSError("smtp down")

    send_safely(Broken(), Mail("a@example.com", "Reset", "Body"))
    assert "could not be sent" in caplog.text


def test_file_mailer_writes_eml_and_keeps_links_out_of_the_log(tmp_path, caplog) -> None:  # type: ignore[no-untyped-def]
    with caplog.at_level(logging.WARNING):
        FileMailer(str(tmp_path), "no-reply@leadic.example").send(
            Mail("a@example.com", "Reset", "Open http://x/set-password#token=TOPSECRET"))
    files = list(tmp_path.glob("*.eml"))
    assert len(files) == 1
    assert b"TOPSECRET" in files[0].read_bytes()
    assert "TOPSECRET" not in caplog.text
