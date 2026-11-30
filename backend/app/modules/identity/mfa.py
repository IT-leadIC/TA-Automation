"""TOTP MFA (RFC 6238): 6 digits, 30-second steps, +/-1 step clock tolerance,
and replay protection (a code's time step can be used only once)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

import pyotp

ISSUER = "LeadIC Recruit"
_STEP = 30
_VALID_WINDOW = 1

RECOVERY_CODE_COUNT = 10


def new_secret() -> str:
    return pyotp.random_base32(length=32)  # 160 bits


def provisioning_uri(secret: str, account_name: str) -> str:
    return pyotp.TOTP(secret, interval=_STEP).provisioning_uri(name=account_name, issuer_name=ISSUER)


def verify(secret: str, code: str, *, last_used_step: int | None, now: float | None = None) -> int | None:
    """Return the matched time step if ``code`` is valid and not replayed, else None.

    The caller stores the returned step as the user's ``mfa_last_step``.
    """
    code = code.strip().replace(" ", "")
    if len(code) != 6 or not code.isdigit():
        return None
    totp = pyotp.TOTP(secret, interval=_STEP)
    current = int((time.time() if now is None else now) // _STEP)
    matched: int | None = None
    for step in range(current - _VALID_WINDOW, current + _VALID_WINDOW + 1):
        # Compare every candidate (no early exit) to keep timing uniform.
        if hmac.compare_digest(totp.at(step * _STEP), code):
            matched = step
    if matched is None or (last_used_step is not None and matched <= last_used_step):
        return None
    return matched


def new_recovery_codes() -> list[str]:
    """One-time recovery codes shown once at enrolment (stored hashed)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I confusion
    return [
        "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(2))
        for _ in range(RECOVERY_CODE_COUNT)
    ]


def normalise_recovery_code(code: str) -> str:
    return code.strip().upper().replace(" ", "").replace("-", "")


def hash_recovery_code(code: str) -> str:
    """SHA-256 of the normalised code. Codes carry 50 random bits and are single-use, and
    attempts count towards account lockout, so a fast indexed hash is appropriate."""
    return hashlib.sha256(normalise_recovery_code(code).encode("ascii")).hexdigest()
