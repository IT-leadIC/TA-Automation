"""Requirement workflow rules, kept free of database code so they are tested exhaustively.

    draft ──activate──► active ◄──resume── on_hold
      │                 │  └──hold──────────►┘
      │                 ├──close (filled)──► closed ──reopen──► active
      └──cancel──►  cancelled ◄──cancel── (active, on_hold)

A requirement can be activated only when it is complete enough for recruiters to source
against: client active, title, domain, experience range, at least one mandatory skill, and at
least one recruiter assigned.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"active", "cancelled"}),
    "active": frozenset({"on_hold", "closed", "cancelled"}),
    "on_hold": frozenset({"active", "closed", "cancelled"}),
    "closed": frozenset({"active"}),  # reopen
    "cancelled": frozenset(),
}

# Changes that must be explained (shown in history and reports).
REASON_REQUIRED = frozenset({("active", "on_hold"), ("active", "closed"), ("on_hold", "closed"),
                             ("active", "cancelled"), ("on_hold", "cancelled"), ("closed", "active")})

EDITABLE = frozenset({"draft", "active", "on_hold"})
WORKING = frozenset({"active", "on_hold"})  # recruiters are expected to be assigned


def can_transition(current: str, target: str) -> bool:
    return target in TRANSITIONS.get(current, frozenset())


def needs_reason(current: str, target: str) -> bool:
    return (current, target) in REASON_REQUIRED


@dataclass(frozen=True, slots=True)
class ReadinessInput:
    client_active: bool
    title: str
    domain_set: bool
    exp_min: Decimal | None
    exp_max: Decimal | None
    mandatory_skills: int
    active_recruiters: int
    deadline: date | None
    today: date


def activation_problems(r: ReadinessInput) -> list[str]:
    """Everything that stops activation, in the order a manager would fix it."""
    problems: list[str] = []
    if not r.client_active:
        problems.append("The client is inactive.")
    if not r.title.strip():
        problems.append("Add a job title.")
    if not r.domain_set:
        problems.append("Choose the VLSI domain.")
    if r.exp_min is None or r.exp_max is None:
        problems.append("Set the experience range.")
    if r.mandatory_skills == 0:
        problems.append("Add at least one mandatory skill.")
    if r.active_recruiters == 0:
        problems.append("Assign at least one recruiter.")
    if r.deadline is not None and r.deadline < r.today:
        problems.append("The deadline is in the past.")
    return problems
