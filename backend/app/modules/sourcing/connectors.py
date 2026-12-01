"""External sourcing platforms (ADR-010, docs/01 section 9, docs/03).

Every platform supports two modes that need no third-party approval:
  assisted     LeadIC writes the search string; the recruiter runs it on the platform under
               LeadIC's licence and imports the results (export file or resumes).
  file import  spreadsheets and resume bundles, always available.

``live`` is refused until a connector is implemented from the platform's official documentation
after LeadIC obtains API access. No endpoint is guessed and no page is scraped.

``mock`` returns made-up profiles so the connector path can be tested end to end. It is refused
in production so sample people never enter the real talent database.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from app.modules.sourcing.boolean import Criteria


@dataclass(frozen=True, slots=True)
class Connector:
    key: str
    label: str
    live_implemented: bool
    live_status: str  # shown to admins: why live mode is (not) available
    file_hint: str    # what to import from this platform


CONNECTORS: dict[str, Connector] = {
    "naukri": Connector(
        "naukri", "Naukri (Resdex)", False,
        "No Naukri API access is confirmed for LeadIC. Ask the Naukri account manager (docs/03 section 4).",
        "Excel/CSV export of search results, or downloaded CVs as a ZIP"),
    "linkedin": Connector(
        "linkedin", "LinkedIn Recruiter", False,
        "LinkedIn integrations are for approved partners only; LeadIC has no approval. LinkedIn pages are never "
        "scraped or automated.",
        "Resumes or PDF profiles saved by the recruiter, or a spreadsheet of names and profile links"),
    "weekday": Connector(
        "weekday", "Weekday", False,
        "Weekday has not confirmed an API. Ask Weekday for API documentation (docs/03 section 4).",
        "Candidate export from the Weekday portal, or resumes as a ZIP"),
}

DEFAULT_MODE = "assisted"


@dataclass(frozen=True, slots=True)
class MockProfile:
    external_id: str
    full_name: str
    current_title: str
    total_exp_years: float
    current_location: str
    skills: list[str]


_SAMPLE_NAMES = ("Aarav Mehta", "Divya Iyer", "Rohan Das", "Priya Menon", "Karthik Bose", "Neha Kulkarni",
                 "Vikram Shetty", "Ananya Ghosh")


def mock_search(source: str, c: Criteria, limit: int = 5) -> list[MockProfile]:
    """Deterministic sample results for a query (same criteria, same results)."""
    seed = hashlib.sha256(f"{source}|{c.title}|{[s.name for s in c.mandatory]}".encode()).hexdigest()
    base_exp = c.exp_min if c.exp_min is not None else 3.0
    out = []
    for i in range(limit):
        out.append(MockProfile(
            external_id=f"MOCK-{source[:2].upper()}-{seed[:6]}-{i + 1:02d}",
            full_name=f"Sample {_SAMPLE_NAMES[(int(seed[6:10], 16) + i) % len(_SAMPLE_NAMES)]}",
            current_title=c.title,
            total_exp_years=round(base_exp + i * 0.5, 1),
            current_location=c.locations[i % len(c.locations)] if c.locations else "Bengaluru",
            skills=[s.name for s in c.mandatory][: 1 + i % 3],
        ))
    return out
