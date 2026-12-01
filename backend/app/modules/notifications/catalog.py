"""The notification types of specification section 15. Codes are stored; labels are shown."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NotificationType:
    code: str
    label: str
    description: str
    email_default: bool  # whether email is approved for this type until an administrator changes it


TYPES: tuple[NotificationType, ...] = (
    NotificationType("requirement.assigned", "New job assignments",
                     "You were assigned to a requirement.", False),
    NotificationType("sourcing.progress", "Candidate sourcing progress",
                     "An import or sourcing run you started has finished, with its counts.", False),
    NotificationType("duplicate.review", "Duplicate review",
                     "A daily note when possible duplicate profiles are waiting for review.", False),
    NotificationType("candidate.awaiting_action", "Candidates awaiting your action",
                     "A candidate replied to your message, or candidates have waited too long at a step you own.",
                     False),
    NotificationType("approval", "Manager approval",
                     "A shortlist, client submission, offer or message needs your decision, or your request was "
                     "decided.", True),
    NotificationType("interview.scheduled", "Interview scheduling",
                     "You were added to, moved from or removed from an interview, and a reminder before it starts.",
                     True),
    NotificationType("interview.feedback_pending", "Interview feedback pending",
                     "An interview you took part in or arranged is over and feedback is missing.", True),
    NotificationType("client.feedback", "Client feedback",
                     "A client answered a submission, or a submission has waited too long for an answer.", False),
    NotificationType("offer.followup", "Offer follow-up",
                     "A released offer has no answer yet, or the candidate answered.", True),
    NotificationType("joining.confirmation", "Joining confirmation",
                     "A joining date is close or has passed without confirmation.", True),
    NotificationType("requirement.deadline", "Requirement deadline",
                     "A requirement you work on is close to its deadline or past it.", True),
    NotificationType("integration.failure", "Integration failure",
                     "Email could not be sent or a mailbox could not be read.", True),
)

BY_CODE: dict[str, NotificationType] = {t.code: t for t in TYPES}
CODES: tuple[str, ...] = tuple(BY_CODE)
