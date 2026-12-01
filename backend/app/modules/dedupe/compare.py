"""Duplicate scoring between two candidate profiles (pure functions, no database).

The model is a transparent weighted rule set (docs/01 section 8), so every flag can be
explained to a recruiter and the weights can be tuned from reviewers' decisions later.

    Exact:  same email or same LinkedIn profile           -> class "exact", confidence 100
    Other:  points from the signals below, capped at 99
            >= 70 high   >= 50 medium   >= 35 low   (below 35: not reported)

Signals                                          points
    same phone number                              +45
    name similarity >= 92 / >= 85 / >= 75          +30 / +20 / +10
    names clearly different (< 60)                 -25
    shared employer                                +15
    same institute and graduation year             +15
    resume text similarity >= 0.6 / >= 0.4         +25 / +15
    skill overlap (Jaccard) >= 0.6                 +5
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

HIGH, MEDIUM, LOW = 70, 50, 35

_HONORIFICS = {"mr", "mrs", "ms", "miss", "dr", "er", "prof", "shri", "smt", "kumari"}
_COMPANY_NOISE = {
    "pvt", "private", "ltd", "limited", "llp", "inc", "incorporated", "corp", "corporation", "co", "company",
    "india", "technologies", "technology", "tech", "solutions", "systems", "semiconductors", "semiconductor", "semi",
    "the", "and", "&",
}


@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    emails: frozenset[str] = frozenset()
    phones: frozenset[str] = frozenset()
    linkedins: frozenset[str] = frozenset()
    employers: frozenset[str] = frozenset()          # normalised with normalise_employer
    education: frozenset[tuple[str, int]] = frozenset()  # (normalised institute, graduation year)
    skills: frozenset[str] = frozenset()             # skill ids
    shingles: frozenset[int] = frozenset()           # resume_shingles(text)


@dataclass(frozen=True)
class Reason:
    signal: str      # machine code, e.g. "same_phone"
    detail: str      # shown to the reviewer; never contains the contact value itself
    points: int


@dataclass(frozen=True)
class Match:
    classification: str  # exact | high | medium | low
    confidence: int
    reasons: tuple[Reason, ...] = field(default_factory=tuple)


# --- normalisation -------------------------------------------------------------------------------
def normalise_name(name: str) -> str:
    tokens = re.sub(r"[^\w\s]", " ", name.lower()).split()
    return " ".join(t for t in tokens if t not in _HONORIFICS)


def normalise_employer(name: str) -> str:
    tokens = re.sub(r"[^\w\s&]", " ", name.lower()).split()
    kept = [t for t in tokens if t not in _COMPANY_NOISE]
    return " ".join(kept) or " ".join(tokens)


def normalise_institute(name: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", name.lower()).split())


def resume_shingles(text: str | None, size: int = 5, cap: int = 5000) -> frozenset[int]:
    """Hashes of overlapping 5-word sequences: robust to formatting, sensitive to real content."""
    if not text:
        return frozenset()
    words = re.findall(r"[a-z0-9]+", text.lower())
    out: set[int] = set()
    for i in range(max(len(words) - size + 1, 0)):
        digest = hashlib.blake2b(" ".join(words[i:i + size]).encode(), digest_size=8).digest()
        out.add(int.from_bytes(digest, "big", signed=True))
        if len(out) >= cap:
            break
    return frozenset(out)


# --- similarity ----------------------------------------------------------------------------------
def name_similarity(a: str, b: str) -> int:
    """0-100. Word order is ignored ("Sharma Priya" = "Priya Sharma") and an initial matches the
    word it abbreviates ("P Sharma" ~ "Priya Sharma")."""
    na, nb = normalise_name(a), normalise_name(b)
    if not na or not nb:
        return 0
    score = fuzz.token_sort_ratio(na, nb)
    if _initials_match(na.split(), nb.split()) or _initials_match(nb.split(), na.split()):
        score = max(score, 88)  # every word matched, at least one only by its initial
    return int(score)


def _initials_match(abbreviated: list[str], full: list[str]) -> bool:
    """True if every word of ``abbreviated`` appears in ``full``, at least one only as an initial."""
    if not any(len(t) == 1 for t in abbreviated):
        return False
    rest = list(full)
    for t in abbreviated:
        hit = next((w for w in rest if w == t or (len(t) == 1 and w.startswith(t))), None)
        if hit is None:
            return False
        rest.remove(hit)
    return True


def _shared_employers(a: frozenset[str], b: frozenset[str]) -> list[str]:
    """Employers in both histories, allowing spelling variants ("acme" ~ "acme semi")."""
    return sorted({x for x in a for y in b if x == y or fuzz.token_set_ratio(x, y) >= 90})


def _jaccard(a: frozenset[object], b: frozenset[object]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def score(a: Profile, b: Profile) -> Match | None:
    if a.emails & b.emails:
        return Match("exact", 100, (Reason("same_email", "Same email address", 100),))
    if a.linkedins & b.linkedins:
        return Match("exact", 100, (Reason("same_linkedin", "Same LinkedIn profile", 100),))

    reasons: list[Reason] = []
    if a.phones & b.phones:
        reasons.append(Reason("same_phone", "Same phone number", 45))
    sim = name_similarity(a.name, b.name)
    if sim >= 92:
        reasons.append(Reason("name", f"Names almost identical ({sim}% similar)", 30))
    elif sim >= 85:
        reasons.append(Reason("name", f"Very similar names ({sim}%)", 20))
    elif sim >= 75:
        reasons.append(Reason("name", f"Similar names ({sim}%)", 10))
    elif sim < 60:
        reasons.append(Reason("name_differs", f"Names differ ({sim}% similar)", -25))
    shared_employers = _shared_employers(a.employers, b.employers)
    if shared_employers:
        reasons.append(Reason("employer", f"Worked at the same company ({', '.join(shared_employers[:2])})", 15))
    shared_edu = a.education & b.education
    if shared_edu:
        inst, year = sorted(shared_edu)[0]
        reasons.append(Reason("education", f"Same institute and graduation year ({inst}, {year})", 15))
    resume = _jaccard(a.shingles, b.shingles)
    if resume >= 0.6:
        reasons.append(Reason("resume", f"Resumes largely identical ({round(resume * 100)}% overlap)", 25))
    elif resume >= 0.4:
        reasons.append(Reason("resume", f"Resumes overlap substantially ({round(resume * 100)}%)", 15))
    skills = _jaccard(a.skills, b.skills)
    if skills >= 0.6:
        reasons.append(Reason("skills", f"Similar skill set ({round(skills * 100)}% overlap)", 5))

    total = min(sum(r.points for r in reasons), 99)
    if total >= HIGH:
        cls = "high"
    elif total >= MEDIUM:
        cls = "medium"
    elif total >= LOW:
        cls = "low"
    else:
        return None
    return Match(cls, total, tuple(sorted(reasons, key=lambda r: -r.points)))
