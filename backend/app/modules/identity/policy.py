"""Pure login/session policy rules (no database), so they are unit-tested exhaustively."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True, slots=True)
class LockoutState:
    failed_logins: int
    locked_until: datetime | None


def is_locked(state: LockoutState, now: datetime) -> bool:
    return state.locked_until is not None and state.locked_until > now


def register_failure(
    state: LockoutState, now: datetime, *, max_failures: int, lockout: timedelta
) -> LockoutState:
    """Count a failed attempt; lock when the threshold is reached. Attempts during a lock
    do not extend it (so an attacker cannot keep a real user locked out forever by
    hammering; per-IP rate limiting handles that)."""
    if is_locked(state, now):
        return state
    failures = state.failed_logins + 1
    if failures >= max_failures:
        return LockoutState(0, now + lockout)
    return LockoutState(failures, None)


def register_success() -> LockoutState:
    return LockoutState(0, None)


@dataclass(frozen=True, slots=True)
class SessionTimes:
    created_at: datetime
    last_seen_at: datetime


def session_expired(
    s: SessionTimes, now: datetime, *, idle: timedelta, absolute: timedelta
) -> bool:
    return now - s.last_seen_at >= idle or now - s.created_at >= absolute


def should_touch(s: SessionTimes, now: datetime, *, every: timedelta = timedelta(minutes=1)) -> bool:
    """Write last_seen_at at most once a minute, not on every request."""
    return now - s.last_seen_at >= every


def new_token() -> str:
    """256-bit random bearer token for sessions and password-reset links."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> bytes:
    """Tokens are stored as SHA-256 digests: a database leak does not leak live sessions.
    (High-entropy tokens do not need a slow hash.)"""
    return hashlib.sha256(token.encode("ascii")).digest()
