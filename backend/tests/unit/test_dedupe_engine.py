"""Duplicate scoring engine: classes, confidence and the reasons a reviewer sees."""

from __future__ import annotations

import pytest

from app.modules.dedupe.compare import (
    Profile,
    name_similarity,
    normalise_employer,
    normalise_institute,
    resume_shingles,
    score,
)

RESUME = """Senior STA engineer with six years of timing closure experience on 7nm and 5nm SoCs using
PrimeTime and Tempus, owning signoff for multiple tapeouts, ECO generation and constraint reviews."""


def p(name: str, **kw: object) -> Profile:
    return Profile(id=name, name=name, **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize(("a", "b", "low", "high"), [
    ("Priya Sharma", "Sharma Priya", 100, 100),          # word order
    ("P. Sharma", "Priya Sharma", 88, 100),              # initial
    ("V Subramanian", "Venkata Subramanian", 88, 100),   # initial, either order
    ("Dr. K. Ravi Kumar", "Ravi Kumar K", 100, 100),     # honorific and initial position
    ("Priya Sharma", "Rahul Verma", 0, 59),              # different people
    ("P Kumar", "Priya Sharma", 0, 59),                  # an initial alone is not enough
])
def test_name_similarity(a: str, b: str, low: int, high: int) -> None:
    assert low <= name_similarity(a, b) <= high


def test_company_and_institute_normalisation() -> None:
    assert normalise_employer("Acme Semiconductors India Pvt. Ltd.") == normalise_employer("ACME Semi") == "acme"
    assert normalise_institute("I.I.T.  Madras") == "i i t madras"


def test_same_email_or_linkedin_is_exact() -> None:
    m = score(p("Priya Sharma", emails=frozenset({"x@y.com"})), p("Someone Else", emails=frozenset({"x@y.com"})))
    assert m is not None and m.classification == "exact" and m.confidence == 100
    m = score(p("A", linkedins=frozenset({"linkedin.com/in/a"})), p("B", linkedins=frozenset({"linkedin.com/in/a"})))
    assert m is not None and m.classification == "exact"


def test_phone_plus_name_plus_employer_is_high() -> None:
    a = p("Priya Sharma", phones=frozenset({"+919876543210"}), employers=frozenset({"acme"}))
    b = p("P Sharma", phones=frozenset({"+919876543210"}), employers=frozenset({"acme semi"}))
    m = score(a, b)
    assert m is not None and m.classification == "high" and m.confidence == 80
    assert [r.signal for r in m.reasons] == ["same_phone", "name", "employer"]
    assert all("+91" not in r.detail for r in m.reasons)  # reasons never show the contact value


def test_shared_phone_with_a_different_name_is_not_reported() -> None:
    shared = frozenset({"+919876543210"})
    assert score(p("Priya Sharma", phones=shared), p("Rahul Verma", phones=shared)) is None


def test_same_resume_and_name_without_contact_overlap_is_medium_or_high() -> None:
    sh = resume_shingles(RESUME)
    a = p("Priya Sharma", shingles=sh, employers=frozenset({"acme"}))
    b = p("Priya Sharma", shingles=resume_shingles(RESUME + " Bengaluru, India."), employers=frozenset({"acme"}))
    m = score(a, b)
    assert m is not None and m.classification == "high"
    assert any(r.signal == "resume" for r in m.reasons)


def test_similar_name_alone_is_not_enough() -> None:
    assert score(p("Priya Sharma"), p("Priya Sharma")) is None  # 30 points: common names are common


def test_education_counts_only_with_institute_and_year() -> None:
    edu = frozenset({("nit trichy", 2015)})
    m = score(p("Arjun Rao", education=edu, employers=frozenset({"acme"})),
              p("Arjun Rao", education=edu, employers=frozenset({"acme"})))
    assert m is not None and m.classification == "medium" and m.confidence == 60


def test_resume_shingles_ignore_formatting() -> None:
    assert resume_shingles("PrimeTime,  Tempus;\nSTA signoff at 5nm") == resume_shingles("primetime tempus sta signoff at 5nm")
    assert resume_shingles(None) == frozenset()


def test_every_reviewer_decision_maps_to_a_valid_case_status() -> None:
    from typing import get_args

    from app.modules.dedupe.models import CASE_STATUSES
    from app.modules.dedupe.router import DECISION_STATUS, DecisionIn

    decisions = set(get_args(DecisionIn.model_fields["decision"].annotation))
    assert decisions == set(DECISION_STATUS)
    assert set(DECISION_STATUS.values()) <= set(CASE_STATUSES)
