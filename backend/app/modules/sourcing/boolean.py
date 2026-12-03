"""Search strings for external platforms, built locally from the requirement (no AI, no external call).

The recruiter copies the string into Naukri, LinkedIn Recruiter or Weekday and runs it under
LeadIC's own licence (assisted mode, ADR-010). Only the widely supported Boolean forms are used:
AND, OR, NOT in capitals, "quoted phrases" and (brackets). Each platform's own help is the authority
on what its search box accepts, so the output also includes a plain keyword list as a fallback.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_ALIASES = 4  # per skill: more terms rarely help and make strings hard to read


@dataclass(frozen=True, slots=True)
class SkillTerm:
    name: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Criteria:
    title: str
    mandatory: tuple[SkillTerm, ...] = ()
    preferred: tuple[SkillTerm, ...] = ()
    domain: str | None = None
    subdomain: str | None = None
    exp_min: float | None = None
    exp_max: float | None = None
    locations: tuple[str, ...] = ()
    notice_max_days: int | None = None
    exclude: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SearchString:
    boolean: str
    broad: str  # fewer required terms, for when the strict string finds too few people
    keywords: list[str]
    filters: dict[str, str] = field(default_factory=dict)


_SENIORITY = re.compile(r"\b(senior|sr\.?|junior|jr\.?|lead|principal|staff|associate|trainee)\b", re.IGNORECASE)


def term(text: str) -> str:
    """One search term: quoted if it has spaces or symbols, so it is matched as a phrase."""
    t = " ".join(text.replace('"', " ").split())
    return f'"{t}"' if re.search(r"[^\w+#.]", t) else t


def any_of(terms: list[str]) -> str:
    unique = list(dict.fromkeys(t for t in terms if t.strip()))
    if not unique:
        return ""
    parts = [term(t) for t in unique]
    return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"


def _dedupe_ci(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for t in items:
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out


def title_variants(c: Criteria) -> list[str]:
    """The title, the title without seniority words, and '<subdomain> engineer'."""
    out = [c.title.strip()]
    plain = " ".join(_SENIORITY.sub(" ", c.title).split())
    out.append(plain)
    if c.subdomain:
        out.append(f"{c.subdomain} Engineer")
    elif c.domain:
        out.append(f"{c.domain} Engineer")
    return _dedupe_ci(out)


def _skill_group(s: SkillTerm) -> str:
    # Aliases of one or two letters ("pt", "dc") match unrelated words on the job sites, so they are left out.
    return any_of([s.name, *[a for a in s.aliases if len(a) > 2][:MAX_ALIASES]])


def _years(c: Criteria) -> str:
    def fmt(v: float) -> str:
        return f"{v:g}"
    if c.exp_min is not None and c.exp_max is not None:
        return f"{fmt(c.exp_min)} to {fmt(c.exp_max)} years"
    if c.exp_min is not None:
        return f"at least {fmt(c.exp_min)} years"
    if c.exp_max is not None:
        return f"up to {fmt(c.exp_max)} years"
    return ""


def build(c: Criteria) -> SearchString:
    titles = any_of(title_variants(c))
    musts = [g for g in (_skill_group(s) for s in c.mandatory) if g]
    nots = " ".join(f"NOT {term(x)}" for x in c.exclude if x.strip())

    strict = " AND ".join(p for p in [titles, *musts] if p)
    # Broad: title or domain, plus only the first two mandatory skills.
    extra = [x for x in (c.subdomain, c.domain) if x]
    broad = " AND ".join(p for p in [any_of(_dedupe_ci([*title_variants(c), *extra])), *musts[:2]] if p)
    if nots:
        strict, broad = f"{strict} {nots}".strip(), f"{broad} {nots}".strip()

    keywords = _dedupe_ci([c.title.strip(), *[s.name for s in c.mandatory], *[s.name for s in c.preferred],
                           *([c.subdomain] if c.subdomain else [])])
    filters = {k: v for k, v in {
        "Experience": _years(c),
        "Locations": ", ".join(c.locations),
        "Notice period": f"{c.notice_max_days} days or less" if c.notice_max_days is not None else "",
        "Good to have (rank, do not require)": ", ".join(s.name for s in c.preferred),
    }.items() if v}
    return SearchString(boolean=strict, broad=broad, keywords=keywords, filters=filters)
