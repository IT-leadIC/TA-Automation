"""Which requirements a user may see (record-level access, docs/04 section 1).

- requirement.view_all       -> every requirement (managers, admins)
- requirement.view_assigned  -> requirements with a CURRENT assignment to the user (recruiters)
- neither                    -> none

Requirements a user may not see are reported as "not found" so their existence is not revealed.
"""

from __future__ import annotations

from sqlalchemy import ColumnElement, exists, false, select, true

from app.modules.identity.principal import Principal
from app.modules.requirements.models import JobRequirement, RequirementAssignment


def visible_requirements(principal: Principal) -> ColumnElement[bool]:
    """A WHERE clause restricting JobRequirement rows to those the principal may see."""
    if principal.can("requirement.view_all"):
        return true()
    if principal.can("requirement.view_assigned"):
        return exists(
            select(RequirementAssignment.id).where(
                RequirementAssignment.requirement_id == JobRequirement.id,
                RequirementAssignment.recruiter_id == principal.user_id,
                RequirementAssignment.unassigned_at.is_(None),
            )
        )
    return false()
