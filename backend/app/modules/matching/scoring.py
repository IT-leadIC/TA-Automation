"""Deterministic, explainable match score (ADR-007). Pure functions, no database.

The score is computed from structured facts and administrator-set weights; the AI only explains it.
Protected characteristics are not inputs: there is no field for them anywhere in these facts.

Components (each 0..1, weighted; a component with nothing to compare is left out, and the
remaining weights are scaled up, so a JD without preferred skills is not marked down for it):

  mandatory_skills  mandatory skills that are not tools. Present = 1; present but fewer years than
                    required = 0.5; present with unknown years where a minimum is set = 0.75.
  tools             EDA tools required (any importance), same rule.
  preferred_skills  share of preferred non-tool skills present.
  experience        relevant years (total if relevant unknown) against the range: inside = 1;
                    below the minimum falls linearly to 0 at half the minimum; above the maximum = 1
                    up to 3 years over, then 0.8. Unknown experience = 0.5.
  domain            same subdomain (or same domain when the requirement names none) = 1;
                    same domain, other subdomain = 0.7; candidate domain unknown = 0.3; other = 0.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal

DEFAULT_WEIGHTS: dict[str, float] = {
    "mandatory_skills": 40, "experience": 25, "domain": 15, "tools": 10, "preferred_skills": 10,
}
LABELS = {
    "mandatory_skills": "Mandatory skills", "experience": "Relevant experience", "domain": "VLSI domain",
    "tools": "Tools", "preferred_skills": "Preferred skills",
}


@dataclass(frozen=True)
class RequiredSkill:
    skill_id: uuid.UUID
    name: str
    is_tool: bool
    mandatory: bool
    min_years: Decimal | None


@dataclass(frozen=True)
class RequirementFacts:
    skills: tuple[RequiredSkill, ...]
    exp_min: Decimal | None
    exp_max: Decimal | None
    domain_id: uuid.UUID | None
    subdomain_id: uuid.UUID | None


@dataclass(frozen=True)
class CandidateFacts:
    skills: dict[uuid.UUID, Decimal | None]  # skill id -> years (None = unknown)
    total_exp: Decimal | None
    relevant_exp: Decimal | None
    domain_id: uuid.UUID | None
    subdomain_id: uuid.UUID | None


@dataclass(frozen=True)
class Component:
    key: str
    label: str
    weight: float
    score: float  # 0..1
    included: bool
    detail: str


@dataclass(frozen=True)
class Score:
    overall: float  # 0..100, one decimal
    components: tuple[Component, ...]
    matched_mandatory: tuple[str, ...] = field(default_factory=tuple)
    missing_mandatory: tuple[str, ...] = field(default_factory=tuple)
    matched_preferred: tuple[str, ...] = field(default_factory=tuple)
    missing_preferred: tuple[str, ...] = field(default_factory=tuple)
    short_on_years: tuple[str, ...] = field(default_factory=tuple)


def _skill_credit(req: RequiredSkill, have: dict[uuid.UUID, Decimal | None]) -> float:
    if req.skill_id not in have:
        return 0.0
    years = have[req.skill_id]
    if req.min_years is None:
        return 1.0
    if years is None:
        return 0.75
    return 1.0 if years >= req.min_years else 0.5


def _experience(facts: RequirementFacts, c: CandidateFacts) -> tuple[float, bool, str]:
    if facts.exp_min is None and facts.exp_max is None:
        return 0.0, False, "No experience range on the requirement"
    years = c.relevant_exp if c.relevant_exp is not None else c.total_exp
    if years is None:
        return 0.5, True, "Experience not recorded"
    lo = facts.exp_min if facts.exp_min is not None else Decimal(0)
    hi = facts.exp_max
    if years < lo:
        floor = lo / 2
        score = 0.0 if years <= floor else float((years - floor) / (lo - floor))
        return score, True, f"{years} yrs, below the {lo} yrs minimum"
    if hi is not None and years > hi:
        return (1.0 if years - hi <= 3 else 0.8), True, f"{years} yrs, above the {hi} yrs maximum"
    return 1.0, True, f"{years} yrs, within range"


def _domain(facts: RequirementFacts, c: CandidateFacts) -> tuple[float, bool, str]:
    if facts.domain_id is None:
        return 0.0, False, "No domain on the requirement"
    if c.domain_id is None:
        return 0.3, True, "Candidate's domain not recorded"
    if c.domain_id != facts.domain_id:
        return 0.0, True, "Different domain"
    if facts.subdomain_id is None or c.subdomain_id == facts.subdomain_id:
        return 1.0, True, "Same domain" if facts.subdomain_id is None else "Same subdomain"
    return 0.7, True, "Same domain, different subdomain"


def score(facts: RequirementFacts, c: CandidateFacts, weights: dict[str, float] | None = None) -> Score:
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    mandatory = [s for s in facts.skills if s.mandatory and not s.is_tool]
    preferred = [s for s in facts.skills if not s.mandatory and not s.is_tool]
    tools = [s for s in facts.skills if s.is_tool]

    def avg(items: list[RequiredSkill]) -> float:
        return sum(_skill_credit(s, c.skills) for s in items) / len(items) if items else 0.0

    comps: list[Component] = []
    for key, items in (("mandatory_skills", mandatory), ("tools", tools), ("preferred_skills", preferred)):
        have = [s.name for s in items if s.skill_id in c.skills]
        detail = f"{len(have)} of {len(items)}" if items else "None listed on the requirement"
        comps.append(Component(key, LABELS[key], w[key], avg(items), bool(items), detail))
    exp_score, exp_inc, exp_detail = _experience(facts, c)
    comps.append(Component("experience", LABELS["experience"], w["experience"], exp_score, exp_inc, exp_detail))
    dom_score, dom_inc, dom_detail = _domain(facts, c)
    comps.append(Component("domain", LABELS["domain"], w["domain"], dom_score, dom_inc, dom_detail))

    weight_total = sum(x.weight for x in comps if x.included)
    overall = (sum(x.weight * x.score for x in comps if x.included) / weight_total * 100) if weight_total else 0.0
    needs = [s for s in facts.skills if s.mandatory]
    return Score(
        overall=round(overall, 1),
        components=tuple(sorted(comps, key=lambda x: -x.weight)),
        matched_mandatory=tuple(s.name for s in needs if s.skill_id in c.skills),
        missing_mandatory=tuple(s.name for s in needs if s.skill_id not in c.skills),
        matched_preferred=tuple(s.name for s in facts.skills if not s.mandatory and s.skill_id in c.skills),
        missing_preferred=tuple(s.name for s in facts.skills if not s.mandatory and s.skill_id not in c.skills),
        short_on_years=tuple(s.name for s in facts.skills if 0 < _skill_credit(s, c.skills) < 1),
    )


def validate_weights(weights: dict[str, float]) -> dict[str, float]:
    if set(weights) != set(DEFAULT_WEIGHTS):
        raise ValueError(f"weights must be given for exactly: {', '.join(DEFAULT_WEIGHTS)}")
    if any(v < 0 or v > 100 for v in weights.values()) or sum(weights.values()) <= 0:
        raise ValueError("each weight must be between 0 and 100, and at least one above 0")
    return {k: float(v) for k, v in weights.items()}
