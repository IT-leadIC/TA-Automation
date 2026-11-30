"""Normalise candidate identifiers so the same person matches however their details were typed.

Rules are deliberately conservative: a value that cannot be normalised confidently returns
None and is simply not used for matching (it is still stored as typed on the profile).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

_EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")
_EMAIL_IN_TEXT = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
# Phone-like runs: optional +, digits with spaces, dots, dashes or brackets, 10-15 digits in total.
_PHONE_IN_TEXT = re.compile(r"(?<![\w/])\+?\(?\d[\d\s().-]{8,18}\d(?![\w/])")
_LINKEDIN_IN_TEXT = re.compile(r"(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/in/[A-Za-z0-9\-_%]+/?", re.I)
_LINKEDIN_SLUG = re.compile(r"^[a-z0-9\-_%]{3,100}$")


def email(value: str | None) -> str | None:
    if not value:
        return None
    v = value.strip().lower()
    return v if _EMAIL.match(v) and len(v) <= 254 else None


def phone(value: str | None, default_country: str = "91") -> str | None:
    """E.164 (+<country><number>). Ten-digit numbers starting 6-9 are Indian mobiles (+91).
    A leading 0 (trunk prefix) on an Indian number is dropped."""
    if not value:
        return None
    raw = value.strip().lstrip("(").strip()  # "(+44) 20 ..." is written with the country code in brackets
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+"):
        return f"+{digits}" if 8 <= len(digits) <= 15 else None
    if raw.startswith("00") and 10 <= len(digits) - 2 <= 15:
        return f"+{digits[2:]}"
    if len(digits) == 11 and digits.startswith("0") and digits[1] in "6789":
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return f"+{default_country}{digits}"
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return f"+{digits}"
    return None


def linkedin(value: str | None) -> str | None:
    """Canonical form ``linkedin.com/in/<slug>`` (lower-case, no scheme, query or trailing slash)."""
    if not value:
        return None
    v = value.strip()
    if "://" not in v:
        v = "https://" + v
    parts = urlsplit(v)
    host = (parts.hostname or "").lower()
    if not (host == "linkedin.com" or host.endswith(".linkedin.com")):
        return None
    segments = [s for s in parts.path.split("/") if s]
    if len(segments) < 2 or segments[0].lower() != "in":
        return None
    slug = segments[1].lower()
    return f"linkedin.com/in/{slug}" if _LINKEDIN_SLUG.match(slug) else None


@dataclass
class ContactSuggestions:
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    linkedin_urls: list[str] = field(default_factory=list)


def suggest_contacts(text: str, limit: int = 3) -> ContactSuggestions:
    """Contact details found in resume text, normalised and de-duplicated, in order of appearance.
    Done locally with rules: candidate contact data is never sent to an external service for this."""
    out = ContactSuggestions()
    for m in _EMAIL_IN_TEXT.finditer(text):
        e = email(m.group(0))
        if e and e not in out.emails:
            out.emails.append(e)
    for m in _PHONE_IN_TEXT.finditer(text):
        p = phone(m.group(0))
        if p and p not in out.phones:
            out.phones.append(p)
    for m in _LINKEDIN_IN_TEXT.finditer(text):
        li = linkedin(m.group(0))
        if li and li not in out.linkedin_urls:
            out.linkedin_urls.append(li)
    out.emails, out.phones, out.linkedin_urls = out.emails[:limit], out.phones[:limit], out.linkedin_urls[:limit]
    return out


def mask_email(value: str | None) -> str | None:
    """'priya.sharma@gmail.com' -> 'p•••••••••a@gmail.com' (enough to recognise, not to contact)."""
    if not value or "@" not in value:
        return None if not value else "•••"
    local, _, domain = value.partition("@")
    shown = local[0] + "•" * max(len(local) - 2, 1) + (local[-1] if len(local) > 1 else "")
    return f"{shown}@{domain}"


def mask_phone(value: str | None) -> str | None:
    """'+919876543210' -> '+91 ••••• ••210'."""
    if not value:
        return None
    digits = re.sub(r"\D", "", value)
    return f"+{digits[:2]} ••••• ••{digits[-3:]}" if len(digits) >= 8 else "•••"
