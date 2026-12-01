"""Notification catalogue, settings and helpers (no database)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.modules.hiring.models import Interview
from app.modules.notifications.catalog import CODES, TYPES
from app.modules.notifications.service import NotificationSettings, app_link, when


def test_catalogue_covers_the_twelve_kinds_of_section_15() -> None:
    labels = [t.label for t in TYPES]
    assert len(CODES) == len(set(CODES)) == 12
    for word in ("job assignments", "sourcing progress", "Duplicate review", "awaiting", "Manager approval",
                 "Interview scheduling", "feedback pending", "Client feedback", "Offer follow-up",
                 "Joining confirmation", "Requirement deadline", "Integration failure"):
        assert any(word in label for label in labels), word


def test_settings_fill_missing_types_and_reject_unknown_ones() -> None:
    s = NotificationSettings.model_validate({"types": {"approval": {"enabled": False}}})
    assert set(s.types) == set(CODES)
    assert s.types["approval"].enabled is False and s.types["approval"].email is False
    assert s.types["integration.failure"].email is True  # default approval for email
    with pytest.raises(ValidationError):
        NotificationSettings.model_validate({"types": {"made.up": {}}})
    with pytest.raises(ValidationError):
        NotificationSettings.model_validate({"idle_days": 0})


def test_helpers() -> None:
    assert when(datetime(2026, 12, 10, 5, 30, tzinfo=UTC)) == "10 Dec 2026, 11:00 AM IST"
    r, a = uuid.uuid4(), uuid.uuid4()
    assert app_link(r, a) == f"/requirements/{r}?application={a}"
    u = uuid.uuid4()
    iv = Interview(interviewers=[{"user_id": str(u), "name": "A"}, {"name": "Client person"}, {"user_id": "bad"}])
    assert iv.internal_user_ids == {u}
