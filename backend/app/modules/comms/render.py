"""Template placeholders: ``{{candidate.first_name}}`` and friends.

Only the listed placeholders exist. Templates are checked when saved, and a message cannot be
sent while it still contains a placeholder (so "Hi {{candidate.first_name}}" never reaches anyone).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PLACEHOLDERS: dict[str, str] = {
    "candidate.first_name": "Candidate's first name",
    "candidate.full_name": "Candidate's full name",
    "requirement.title": "Job title",
    "requirement.locations": "Job locations",
    "requirement.experience": "Experience range, e.g. 4-8 years",
    "client.name": "Client company (only if the client may be named)",
    "recruiter.name": "Your name",
    "recruiter.email": "Your email address",
    "interview.date": "Interview date, e.g. Tue 08 Dec 2026",
    "interview.time": "Interview time (IST), e.g. 3:30 PM",
    "interview.link": "Meeting link or venue",
}

_TOKEN = re.compile(r"\{\{\s*([a-z_]+\.[a-z_]+)\s*\}\}")
_ANY_BRACES = re.compile(r"\{\{[^}]*\}\}")


class TemplateError(ValueError):
    """A template or message uses a placeholder that does not exist or has no value."""


def unknown_placeholders(text: str) -> list[str]:
    """Placeholders used in ``text`` that are not in PLACEHOLDERS (including malformed ``{{...}}``)."""
    bad = [m.group(0) for m in _ANY_BRACES.finditer(text) if not _TOKEN.fullmatch(m.group(0))]
    bad += [m.group(1) for m in _TOKEN.finditer(text) if m.group(1) not in PLACEHOLDERS]
    return list(dict.fromkeys(bad))


def used(text: str) -> set[str]:
    return {m.group(1) for m in _TOKEN.finditer(text)}


@dataclass(frozen=True)
class Rendered:
    subject: str | None
    body: str
    missing: list[str]  # placeholders that had no value; the message cannot be sent until fixed


def render(subject: str | None, body: str, values: dict[str, str | None]) -> Rendered:
    """Fill known placeholders that have values; leave the rest in place and report them."""
    missing: list[str] = []

    def fill(m: re.Match[str]) -> str:
        key = m.group(1)
        value = values.get(key)
        if value:
            return value
        if key not in missing:
            missing.append(key)
        return m.group(0)

    return Rendered(_TOKEN.sub(fill, subject) if subject else subject, _TOKEN.sub(fill, body), missing)


def leftover(text: str) -> list[str]:
    """Placeholders still present in a message about to be sent."""
    return [m.group(0) for m in _ANY_BRACES.finditer(text)]


def first_name(full_name: str) -> str:
    parts = full_name.split()
    if not parts:
        return full_name
    # Initials first ("K. Ravi Kumar", "B Meera"): use the first real name.
    for p in parts:
        if len(p.rstrip(".")) > 1:
            return p
    return parts[0]
