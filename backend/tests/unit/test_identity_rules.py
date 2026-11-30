"""Identity rules without a database: passwords, TOTP, lockout, sessions, permissions."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pyotp
import pytest

from app.modules.identity import mfa, passwords, policy
from app.modules.identity.deps import require_permission
from app.modules.identity.permissions import ALL_CODES, CATALOGUE, DEFAULT_GRANTS, Role

NOW = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)


# --- password hashing and policy -------------------------------------------------------
def test_hash_and_verify() -> None:
    h = passwords.hash_password("Correct-Horse-42")
    assert h.startswith("$argon2id$")
    assert passwords.verify_password(h, "Correct-Horse-42")
    assert not passwords.verify_password(h, "correct-horse-42")
    assert not passwords.verify_password(None, "anything")  # unknown user / invited user
    assert not passwords.verify_password("not-a-hash", "anything")


def _check(pw: str, email: str = "ravi.kumar@leadic.example", name: str = "Ravi Kumar") -> passwords.PolicyResult:
    return passwords.check_password_policy(pw, min_length=12, email=email, full_name=name)


@pytest.mark.parametrize(
    "pw",
    ["Short1!", "alllowercaseletters", "password1234", "Password2026", "aaaaaaaaaaaaaB1",
     "RaviKumar#2026x", "Leadic@20261", " Leading-space-9"],
)
def test_policy_rejects(pw: str) -> None:
    assert not _check(pw).ok


@pytest.mark.parametrize("pw", ["Tiger-Lantern-Sail-7", "correct horse battery staple 9", "Vlsi!Timing#Closure42"])
def test_policy_accepts(pw: str) -> None:
    result = _check(pw)
    assert result.ok, result.problems


# --- TOTP ------------------------------------------------------------------------------
def test_totp_valid_code_and_replay_protection() -> None:
    secret = mfa.new_secret()
    now = 1_800_000_000.0
    code = pyotp.TOTP(secret).at(now)
    step = mfa.verify(secret, code, last_used_step=None, now=now)
    assert step == int(now // 30)
    assert mfa.verify(secret, code, last_used_step=step, now=now) is None  # same code twice


def test_totp_tolerates_one_step_of_clock_drift_only() -> None:
    secret, now = mfa.new_secret(), 1_800_000_000.0
    assert mfa.verify(secret, pyotp.TOTP(secret).at(now - 30), last_used_step=None, now=now) is not None
    assert mfa.verify(secret, pyotp.TOTP(secret).at(now - 90), last_used_step=None, now=now) is None


@pytest.mark.parametrize("bad", ["", "12345", "1234567", "abcdef"])
def test_totp_rejects_malformed_codes(bad: str) -> None:
    assert mfa.verify(mfa.new_secret(), bad, last_used_step=None) is None


def test_recovery_codes_are_unique_and_hash_ignores_formatting() -> None:
    codes = mfa.new_recovery_codes()
    assert len(set(codes)) == mfa.RECOVERY_CODE_COUNT
    code = codes[0]
    assert mfa.hash_recovery_code(code) == mfa.hash_recovery_code(f"  {code.lower().replace('-', ' ')} ")


# --- lockout and session expiry --------------------------------------------------------
def test_lockout_after_max_failures_and_no_extension_while_locked() -> None:
    state = policy.LockoutState(0, None)
    for _ in range(4):
        state = policy.register_failure(state, NOW, max_failures=5, lockout=timedelta(minutes=15))
        assert not policy.is_locked(state, NOW)
    state = policy.register_failure(state, NOW, max_failures=5, lockout=timedelta(minutes=15))
    assert policy.is_locked(state, NOW)
    later = NOW + timedelta(minutes=10)
    assert policy.register_failure(state, later, max_failures=5, lockout=timedelta(minutes=15)) == state
    assert not policy.is_locked(state, NOW + timedelta(minutes=15))


def test_session_idle_and_absolute_expiry() -> None:
    idle, absolute = timedelta(minutes=30), timedelta(hours=12)
    fresh = policy.SessionTimes(NOW, NOW)
    assert not policy.session_expired(fresh, NOW + timedelta(minutes=29), idle=idle, absolute=absolute)
    assert policy.session_expired(fresh, NOW + timedelta(minutes=30), idle=idle, absolute=absolute)
    busy = policy.SessionTimes(NOW, NOW + timedelta(hours=12))
    assert policy.session_expired(busy, NOW + timedelta(hours=12, minutes=1), idle=idle, absolute=absolute)


def test_tokens_are_random_and_stored_as_digests() -> None:
    a, b = policy.new_token(), policy.new_token()
    assert a != b and len(a) >= 43
    assert len(policy.hash_token(a)) == 32
    assert policy.hash_token(a) != policy.hash_token(b)


# --- permissions -----------------------------------------------------------------------
def test_catalogue_codes_are_unique() -> None:
    codes = [p.code for p in CATALOGUE]
    assert len(codes) == len(set(codes))


def test_recruiters_cannot_approve_or_administer() -> None:
    recruiter = DEFAULT_GRANTS[Role.RECRUITER]
    forbidden = {"shortlist.approve", "submission.approve", "offer.approve", "message.approve",
                 "duplicate.merge", "user.manage", "settings.manage", "audit.view", "candidate.export",
                 "candidate.view_compensation", "requirement.view_all"}
    assert not (recruiter & forbidden)


def test_managers_approve_but_do_not_administer_the_system() -> None:
    manager = DEFAULT_GRANTS[Role.MANAGER]
    assert {"shortlist.approve", "submission.approve", "offer.approve"} <= manager
    assert not (manager & {"user.manage", "role.manage", "settings.manage", "integration.manage", "ai.manage"})


def test_admin_has_every_permission() -> None:
    assert DEFAULT_GRANTS[Role.ADMIN] == ALL_CODES


def test_require_permission_rejects_unknown_codes_at_import_time() -> None:
    with pytest.raises(ValueError, match="unknown permission"):
        require_permission("candidate.delete_everything")
