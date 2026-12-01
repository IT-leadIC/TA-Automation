"""Who may see a candidate's contact details and CTC (ADR-017).

Contact (email, phone, LinkedIn):
  - permission candidate.view_contact (recruiters, managers, admins by default: answer to Q6), or
  - the candidate's owner recruiter, or
  - a recruiter CURRENTLY assigned to a requirement the candidate is in, or
  - a reveal by this user in the last 24 hours (audited; used when an administrator removes the
    permission from a role).
Compensation (current / expected CTC): the same, except that a reveal does not include it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.core.clock import utcnow
from app.modules.identity.principal import Principal
from app.modules.pipeline.models import CandidateApplication
from app.modules.requirements.models import RequirementAssignment
from app.modules.talent.models import Candidate, ContactReveal

REVEAL_TTL = timedelta(hours=24)


@dataclass(frozen=True, slots=True)
class Access:
    contact: bool
    compensation: bool
    basis: str  # permission | owner | assigned | revealed | masked


def _assigned_candidates(db: DbSession, user_id: uuid.UUID, candidate_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    stmt = (select(CandidateApplication.candidate_id)
            .join(RequirementAssignment, RequirementAssignment.requirement_id == CandidateApplication.requirement_id)
            .where(CandidateApplication.candidate_id.in_(candidate_ids),
                   RequirementAssignment.recruiter_id == user_id,
                   RequirementAssignment.unassigned_at.is_(None)))
    return set(db.scalars(stmt))


def _revealed(db: DbSession, user_id: uuid.UUID, candidate_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    stmt = select(ContactReveal.candidate_id).where(
        ContactReveal.candidate_id.in_(candidate_ids), ContactReveal.user_id == user_id,
        ContactReveal.revealed_at > utcnow() - REVEAL_TTL)
    return set(db.scalars(stmt))


def access_for(db: DbSession, principal: Principal, candidates: list[Candidate]) -> dict[uuid.UUID, Access]:
    """Access level per candidate, with two queries regardless of how many candidates."""
    ids = [c.id for c in candidates]
    full_contact = principal.can("candidate.view_contact")
    full_ctc = principal.can("candidate.view_compensation")
    if full_contact and full_ctc:
        return {i: Access(True, True, "permission") for i in ids}
    assigned = _assigned_candidates(db, principal.user_id, ids) if ids else set()
    revealed = _revealed(db, principal.user_id, ids) if ids else set()
    result: dict[uuid.UUID, Access] = {}
    for c in candidates:
        if c.owner_recruiter_id == principal.user_id:
            result[c.id] = Access(True, True, "owner")
        elif c.id in assigned:
            result[c.id] = Access(True, True, "assigned")
        else:
            contact = full_contact or c.id in revealed
            basis = "permission" if full_contact else "revealed" if contact else "masked"
            result[c.id] = Access(contact, full_ctc, basis)
    return result
