"""Remove personal data from text before it is sent to an external AI service (docs/01 §6.3).

Only job-related content may leave the server: skills, tools, projects, employers, durations,
education. Removed: the candidate's name, contact details, links, addresses and PIN codes,
compensation figures (for resumes), and protected or identity details (date of birth, gender,
marital status, religion, caste, nationality, family names, ID numbers), which must never be
used for hiring decisions.

Redaction is deliberately aggressive: losing an occasional harmless line costs little; leaking
personal data does not.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_URL = re.compile(r"\b(?:https?://|www\.)\S+|\b[a-z0-9-]+\.(?:com|in|net|org|io|me)/\S*", re.I)
_LINKEDIN = re.compile(r"\b(?:[a-z]{2,3}\.)?linkedin\.com/\S*", re.I)
# Spaces/tabs only (never newlines): a pattern must not join numbers from different lines.
_PHONE = re.compile(r"(?<![\w/])\+?\(?\d[\d \t().-]{8,18}\d(?![\w/])")
_PIN = re.compile(r"(?<!\d)\d{3}[ \t]?\d{3}(?!\d)")  # Indian PIN code (6 digits, optionally 3+3)

# A line mentioning one of these is dropped entirely.
_PROTECTED_LINE = re.compile(
    r"\b(date\s+of\s+birth|birth\s*date|born\s+on|gender|marital|married|unmarried|religion|caste|"
    r"nationality|father'?s?\s+name|mother'?s?\s+name|spouse|husband|wife|passport|aadhaa?r|"
    r"pan\s*(?:no|number|card)|blood\s+group|permanent\s+address|present\s+address|residence)\b"
    # "Label:" forms. No trailing \b: there is no word boundary between ':' and a space.
    r"|(?:^|[^\w])(d\.?\s?o\.?\s?b\.?|age|sex|single|category|address)\s*[:\-]",
    re.I,
)
_COMPENSATION_LINE = re.compile(r"\b(ctc|salary|lpa|lakhs?\s+per|package|compensation|remuneration|stipend)\b",
                                re.I)


@dataclass
class Redacted:
    text: str
    removed: dict[str, int] = field(default_factory=dict)

    def bump(self, kind: str, n: int) -> None:
        if n:
            self.removed[kind] = self.removed.get(kind, 0) + n


def _names_pattern(names: list[str]) -> re.Pattern[str] | None:
    tokens = {t for name in names for t in re.findall(r"[A-Za-z]+", name) if len(t) >= 3}
    full = [re.escape(n.strip()) for n in names if n and n.strip()]
    parts = sorted(full, key=len, reverse=True) + sorted((re.escape(t) for t in tokens), key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(parts) + r")\b", re.I) if parts else None


def redact(text: str | None, *, person_names: list[str] | None = None, keep_compensation: bool = False,
           drop_lines: bool = True, max_chars: int = 40_000) -> Redacted:
    """Return ``text`` with personal data replaced by placeholders, and counts of what was removed.

    ``keep_compensation`` is for job descriptions, whose salary range is not personal data.
    ``drop_lines=False`` is for structured documents built by the application itself (JSON facts
    with no free-text personal fields), where dropping a whole line would corrupt the document.
    """
    out = Redacted("")
    if not text:
        return out
    lines = []
    for line in text[: max_chars * 2].splitlines():
        if not drop_lines:
            lines.append(line)
            continue
        if _PROTECTED_LINE.search(line):
            out.bump("protected_line", 1)
            continue
        if not keep_compensation and _COMPENSATION_LINE.search(line):
            out.bump("compensation_line", 1)
            continue
        lines.append(line)
    s = "\n".join(lines)

    def sub(pattern: re.Pattern[str], placeholder: str, kind: str, value: str) -> str:
        new, n = pattern.subn(placeholder, value)
        out.bump(kind, n)
        return new

    s = sub(_EMAIL, "[EMAIL]", "email", s)
    s = sub(_LINKEDIN, "[PROFILE-LINK]", "link", s)
    s = sub(_URL, "[LINK]", "link", s)
    s = sub(_PHONE, "[PHONE]", "phone", s)
    s = sub(_PIN, "[PIN]", "pin", s)
    names = _names_pattern(person_names or [])
    if names:
        s = sub(names, "[CANDIDATE]", "name", s)
    out.text = s[:max_chars]
    return out
