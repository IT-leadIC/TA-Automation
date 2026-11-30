"""Default pipeline stages (specification section 12) and their sync.

Synced idempotently on start: missing stages are added; existing ones are not changed, so an
administrator's renaming or re-ordering (Phase 12 settings screen) is kept.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.modules.pipeline.models import PipelineStage

# (code, name, category, permission needed to move a candidate INTO the stage)
DEFAULT_STAGES: list[tuple[str, str, str, str | None]] = [
    ("new", "New candidate", "open", None),
    ("ai_screening_pending", "AI screening pending", "open", None),
    ("recruiter_review", "Recruiter review", "active", None),
    ("contact_pending", "Contact pending", "active", None),
    ("contacted", "Contacted", "active", None),
    ("interested", "Interested", "active", None),
    ("not_interested", "Not interested", "closed_neutral", None),
    ("initial_screening", "Initial screening", "active", None),
    ("recruiter_shortlisted", "Recruiter shortlisted", "active", None),
    ("manager_approval", "Manager approval", "active", None),  # the recruiter requests approval
    ("client_submitted", "Client submitted", "active", "submission.approve"),
    ("client_shortlisted", "Client shortlisted", "active", None),
    ("interview_scheduled", "Interview scheduled", "active", None),
    ("interview_completed", "Interview completed", "active", None),
    ("selected", "Selected", "active", None),
    ("offer_released", "Offer released", "active", "offer.approve"),
    ("offer_accepted", "Offer accepted", "active", None),
    ("offer_declined", "Offer declined", "closed_negative", None),
    ("notice_period", "Notice period", "active", None),
    ("joined", "Joined", "success", None),
    ("not_selected", "Not selected", "closed_negative", None),
    ("on_hold", "On hold", "active", None),
    ("withdrawn", "Withdrawn", "closed_neutral", None),
]

FIRST_STAGE = "new"
CLOSED_CATEGORIES = frozenset({"success", "closed_negative", "closed_neutral"})


def sync_stages(db: DbSession) -> int:
    existing = set(db.scalars(select(PipelineStage.code)))
    added = 0
    for order, (code, name, category, permission) in enumerate(DEFAULT_STAGES):
        if code not in existing:
            db.add(PipelineStage(code=code, name=name, sort_order=order * 10, category=category,
                                 required_permission=permission))
            added += 1
    db.commit()
    return added
