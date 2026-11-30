"""Single source of "now" (UTC), so tests can control time."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

BUSINESS_TZ = ZoneInfo("Asia/Kolkata")


def utcnow() -> datetime:
    return datetime.now(UTC)


def today_local() -> date:
    """Today's date in India: deadlines and other calendar dates are business-local."""
    return utcnow().astimezone(BUSINESS_TZ).date()
