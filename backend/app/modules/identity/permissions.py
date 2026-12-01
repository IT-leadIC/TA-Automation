"""Permission catalogue and default role grants.

The catalogue is the single source of truth for permission codes. It is synced into the
``permissions`` table at startup/migration, and default grants seed the three system roles.
Admins may later create custom roles from these codes; they cannot invent new codes, because
every code must be enforced by server-side checks.

Codes for later phases are declared now so role design is reviewed once; a code with no
endpoint yet grants nothing in practice.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    MANAGER = "manager"
    RECRUITER = "recruiter"


@dataclass(frozen=True, slots=True)
class PermissionDef:
    code: str
    description: str
    phase: int


CATALOGUE: tuple[PermissionDef, ...] = (
    # Administration (Phase 2 / 12)
    PermissionDef("user.view", "View user accounts", 2),
    PermissionDef("user.manage", "Create, edit, deactivate users and reset their MFA", 2),
    PermissionDef("role.manage", "Create and edit roles and their permissions", 2),
    PermissionDef("session.manage", "View and revoke other users' sessions", 2),
    PermissionDef("audit.view", "View and export the audit log", 2),
    PermissionDef("settings.manage", "Change system settings, approval rules and retention", 2),
    PermissionDef("integration.manage", "Configure integrations and API credentials", 7),
    PermissionDef("ai.manage", "Configure AI models, budgets and scoring weights", 6),
    # Clients and requirements (Phase 3)
    PermissionDef("client.view", "View clients", 3),
    PermissionDef("client.manage", "Create and edit clients and contacts", 3),
    PermissionDef("requirement.view_assigned", "View requirements assigned to me", 3),
    PermissionDef("requirement.view_all", "View all requirements", 3),
    PermissionDef("requirement.manage", "Create, edit, activate and close requirements", 3),
    PermissionDef("requirement.assign", "Assign recruiters and set targets", 3),
    # Talent database (Phase 4)
    PermissionDef("candidate.view", "Search and view candidate profiles (contact and CTC masked)", 4),
    PermissionDef("candidate.edit", "Create and edit candidate profiles", 4),
    PermissionDef("candidate.view_contact", "See contact details without an audited reveal", 4),
    PermissionDef("candidate.view_compensation", "See current and expected CTC", 4),
    PermissionDef("candidate.reveal_contact", "Reveal masked contact details (audited)", 4),
    PermissionDef("candidate.export", "Export candidate data", 11),
    PermissionDef("candidate.erase", "Run erasure/anonymisation for a data subject request", 12),
    PermissionDef("privacy.manage", "Handle data-subject requests, candidate data exports and retention", 12),
    # Duplicates (Phase 5)
    PermissionDef("duplicate.review", "Review duplicate cases and keep profiles separate", 5),
    PermissionDef("duplicate.merge", "Merge and unmerge candidate profiles", 5),
    # Pipeline (Phase 9)
    PermissionDef("application.manage", "Add candidates to requirements and move stages", 9),
    PermissionDef("shortlist.approve", "Approve recruiter shortlists", 9),
    PermissionDef("submission.prepare", "Prepare client submissions", 9),
    PermissionDef("submission.approve", "Approve and send client submissions", 9),
    PermissionDef("interview.manage", "Schedule interviews and record feedback", 9),
    PermissionDef("offer.manage", "Record offer details and joining status", 9),
    PermissionDef("offer.approve", "Approve offers", 9),
    # Sourcing and communication (Phases 7-8)
    PermissionDef("sourcing.run", "Run sourcing searches and imports", 7),
    PermissionDef("message.draft", "Draft candidate messages", 8),
    PermissionDef("message.send", "Send approved candidate messages", 8),
    PermissionDef("message.approve", "Approve messages that need approval", 8),
    # Reporting (Phase 11)
    PermissionDef("report.view_own", "View my own dashboard and KPIs", 11),
    PermissionDef("report.view_team", "View team and recruiter performance", 11),
    PermissionDef("report.view_all", "View company-wide dashboards and MIS reports", 11),
)

ALL_CODES: frozenset[str] = frozenset(p.code for p in CATALOGUE)

_MANAGER = {
    "user.view",
    "client.view", "client.manage",
    "requirement.view_assigned", "requirement.view_all", "requirement.manage", "requirement.assign",
    "candidate.view", "candidate.edit", "candidate.view_contact", "candidate.view_compensation",
    "candidate.reveal_contact", "candidate.export",
    "duplicate.review", "duplicate.merge",
    "application.manage", "shortlist.approve", "submission.prepare", "submission.approve",
    "interview.manage", "offer.manage", "offer.approve",
    "sourcing.run", "message.draft", "message.send", "message.approve",
    "report.view_own", "report.view_team", "report.view_all",
}  # fmt: skip

_RECRUITER = {
    "client.view",
    "requirement.view_assigned",
    # Q6 (2026-12-01): every recruiter sees every candidate's contact details; CTC stays limited.
    "candidate.view", "candidate.edit", "candidate.view_contact", "candidate.reveal_contact",
    "duplicate.review",
    "application.manage", "submission.prepare", "interview.manage", "offer.manage",
    "sourcing.run", "message.draft", "message.send",
    "report.view_own",
}  # fmt: skip

# Admin administers the system and sees everything, but hiring approvals are a manager
# responsibility in the spec; admins get them too so a small team is never blocked.
DEFAULT_GRANTS: dict[Role, frozenset[str]] = {
    Role.ADMIN: ALL_CODES,
    Role.MANAGER: frozenset(_MANAGER),
    Role.RECRUITER: frozenset(_RECRUITER),
}

ROLE_NAMES: dict[Role, str] = {
    Role.ADMIN: "Administrator",
    Role.MANAGER: "Manager",
    Role.RECRUITER: "Recruiter",
}


def validate_codes(codes: set[str] | frozenset[str]) -> None:
    unknown = set(codes) - ALL_CODES
    if unknown:
        raise ValueError(f"unknown permission codes: {sorted(unknown)}")


for _role, _codes in DEFAULT_GRANTS.items():
    validate_codes(_codes)
