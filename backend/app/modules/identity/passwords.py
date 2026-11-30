"""Password hashing (argon2id) and password policy."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# OWASP-recommended argon2id parameters (m=19 MiB, t=2, p=1) raised modestly for a server.
_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16)

# Verified against when the account does not exist, so response time does not reveal it.
_DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")

_COMMON_FILE = Path(__file__).with_name("common_passwords.txt")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    """Constant-work verification; ``stored_hash=None`` still spends the hashing time."""
    try:
        return _hasher.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)


@lru_cache
def _common_passwords() -> frozenset[str]:
    lines = _COMMON_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(w.strip().lower() for w in lines if w.strip() and not w.startswith("#"))


@dataclass(frozen=True, slots=True)
class PolicyResult:
    ok: bool
    problems: tuple[str, ...]


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def check_password_policy(
    password: str, *, min_length: int, email: str = "", full_name: str = ""
) -> PolicyResult:
    """Length-first policy (NIST SP 800-63B): long passwords, no composition rules beyond
    basic variety, reject common/breached passwords and ones built from the user's identity."""
    problems: list[str] = []
    if len(password) < min_length:
        problems.append(f"Use at least {min_length} characters.")
    if len(password) > 128:
        problems.append("Use at most 128 characters.")
    if password.strip() != password:
        problems.append("Do not start or end with spaces.")
    classes = sum(
        bool(re.search(p, password)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]")
    )
    if classes < 2:
        problems.append("Mix at least two of: lower-case, upper-case, digits, symbols.")
    if len(set(password)) < 5:
        problems.append("Use more varied characters.")

    norm = _normalise(password)
    if password.lower() in _common_passwords() or norm in _common_passwords():
        problems.append("This password is too common. Choose another.")
    stripped = re.sub(r"\d+$", "", norm)  # "leadicdesign2026" -> "leadicdesign"
    if stripped and stripped in _common_passwords():
        problems.append("This password is too common. Choose another.")

    identity_parts = {_normalise(email.split("@")[0])} | {
        _normalise(p) for p in full_name.split() if len(p) >= 3
    }
    if any(part and len(part) >= 3 and part in norm for part in identity_parts):
        problems.append("Do not include your name or email in the password.")
    if "leadic" in norm and len(norm) - len("leadic") < 8:
        problems.append("Do not base the password on the company name.")

    return PolicyResult(not problems, tuple(dict.fromkeys(problems)))
