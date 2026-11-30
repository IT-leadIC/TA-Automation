"""Phase 4 rules without a database: identifier normalisation, resume contact extraction, masking,
pipeline stage definitions."""

from __future__ import annotations

import pytest

from app.modules.identity.permissions import ALL_CODES
from app.modules.pipeline.stages import CLOSED_CATEGORIES, DEFAULT_STAGES, FIRST_STAGE
from app.modules.talent import normalise


@pytest.mark.parametrize(("raw", "expected"), [
    ("98765 43210", "+919876543210"),
    ("+91-98765-43210", "+919876543210"),
    ("09876543210", "+919876543210"),
    ("919876543210", "+919876543210"),
    ("0091 98765 43210", "+919876543210"),
    ("(+44) 20 7946 0958", "+442079460958"),
    ("+1 (408) 555-0100", "+14085550100"),
    ("12345", None),
    ("044-2345678", None),  # landline without country code: not confidently normalisable
    ("", None),
])
def test_phone(raw: str, expected: str | None) -> None:
    assert normalise.phone(raw) == expected


@pytest.mark.parametrize(("raw", "expected"), [
    ("https://www.linkedin.com/in/Priya-Sharma-123/?utm_source=x", "linkedin.com/in/priya-sharma-123"),
    ("in.linkedin.com/in/abc_def", "linkedin.com/in/abc_def"),
    ("linkedin.com/in/ab", None),  # too short to be a real profile slug
    ("https://www.linkedin.com/company/acme", None),
    ("https://evil.example/in/someone", None),
    ("https://linkedin.com.evil.example/in/someone", None),
])
def test_linkedin(raw: str, expected: str | None) -> None:
    assert normalise.linkedin(raw) == expected


def test_email() -> None:
    assert normalise.email("  Priya.Sharma@Gmail.COM ") == "priya.sharma@gmail.com"
    assert normalise.email("not-an-email") is None


RESUME = """PRIYA SHARMA
Senior STA Engineer | priya.sharma@gmail.com | +91 98765 43210 | linkedin.com/in/priyasharma
Alternate: 98765-43211 · Bengaluru
2019 - 2023  Acme Semi, 7nm SoC timing closure (PrimeTime, Tempus). Ref 2023-11-30.
Manager reference: hr@acme.example
"""


def test_suggests_contacts_from_resume_text_without_dates_or_years() -> None:
    s = normalise.suggest_contacts(RESUME)
    assert s.emails == ["priya.sharma@gmail.com", "hr@acme.example"]
    assert s.phones == ["+919876543210", "+919876543211"]
    assert s.linkedin_urls == ["linkedin.com/in/priyasharma"]


def test_masking_keeps_a_hint_but_not_the_value() -> None:
    assert normalise.mask_email("priya.sharma@gmail.com") == "p" + "•" * 10 + "a@gmail.com"
    assert normalise.mask_phone("+919876543210") == "+91 ••••• ••210"
    assert normalise.mask_email(None) is None and normalise.mask_phone(None) is None


def test_default_stages_follow_the_specification() -> None:
    codes = [code for code, *_ in DEFAULT_STAGES]
    assert len(codes) == 23 and len(set(codes)) == 23
    assert codes[0] == FIRST_STAGE
    assert {"joined", "not_selected", "withdrawn", "offer_declined"} <= {
        c for c, _, cat, _ in DEFAULT_STAGES if cat in CLOSED_CATEGORIES}


def test_gated_stages_use_real_permissions() -> None:
    gated = {code: perm for code, _, _, perm in DEFAULT_STAGES if perm}
    assert gated == {"client_submitted": "submission.approve", "offer_released": "offer.approve"}
    assert set(gated.values()) <= ALL_CODES
