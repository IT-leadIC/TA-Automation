"""A candidate's own data: export for an access request, and audited anonymisation for erasure or
the end of the retention period (DPDP Act 2023).

Anonymisation keeps the shape of the history (applications, stages, interviews and offers stay, so
reports remain correct) and removes everything that identifies the person: name, contact details,
identifiers, resumes and their files, notes, employment and education, message text, free-text
comments, AI outputs and duplicate evidence. It cannot be undone.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.clock import utcnow
from app.core.errors import Conflict, NotFound
from app.modules.ai.models import AIAnalysisResult
from app.modules.comms.models import Communication
from app.modules.dedupe.models import CandidateMergeHistory, DuplicateReviewCase
from app.modules.files.models import StoredFile
from app.modules.files.storage import Storage
from app.modules.hiring.models import (
    ApprovalRequest,
    ClientSubmission,
    Interview,
    InterviewFeedback,
    JoiningRecord,
    Offer,
    Screening,
)
from app.modules.identity.principal import Principal
from app.modules.notifications.models import Notification
from app.modules.pipeline.models import CandidateApplication, CandidateStatusHistory
from app.modules.sourcing.models import ImportRow
from app.modules.talent.models import (
    Candidate,
    CandidateConsent,
    CandidateEducation,
    CandidateEmployment,
    CandidateIdentifier,
    CandidateNote,
    CandidateResume,
    CandidateSkill,
    CandidateSource,
)

log = logging.getLogger(__name__)
REMOVED = "[removed: candidate data erased]"


# --- export (access request) ------------------------------------------------------------------
def _plain(v: Any) -> Any:
    if isinstance(v, (uuid.UUID, Decimal)):
        return str(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray, memoryview)):
        return None
    return v


def _rows(db: DbSession, model: Any, *where: Any, skip: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    cols = [c for c in model.__table__.columns if c.name not in skip]
    return [{c.name: _plain(getattr(r, c.key)) for c in cols} for r in db.scalars(select(model).where(*where))]


def export(db: DbSession, actor: Principal, candidate_id: uuid.UUID) -> dict[str, Any]:
    """Everything LeadIC Recruit holds about one candidate, as data the person can be given."""
    c = db.get(Candidate, candidate_id)
    if c is None:
        raise NotFound("Candidate not found.")
    apps = [a.id for a in db.scalars(select(CandidateApplication).where(CandidateApplication.candidate_id == c.id))]
    interviews = [i.id for i in db.scalars(select(Interview).where(Interview.application_id.in_(apps)))]
    out = {
        "exported_at": utcnow().isoformat(),
        "profile": _rows(db, Candidate, Candidate.id == c.id, skip=("search_doc",))[0],
        "identifiers": _rows(db, CandidateIdentifier, CandidateIdentifier.candidate_id == c.id),
        "sources": _rows(db, CandidateSource, CandidateSource.candidate_id == c.id),
        "skills": _rows(db, CandidateSkill, CandidateSkill.candidate_id == c.id),
        "employment": _rows(db, CandidateEmployment, CandidateEmployment.candidate_id == c.id),
        "education": _rows(db, CandidateEducation, CandidateEducation.candidate_id == c.id),
        "resumes": _rows(db, CandidateResume, CandidateResume.candidate_id == c.id, skip=("extracted_text",)),
        "consents": _rows(db, CandidateConsent, CandidateConsent.candidate_id == c.id),
        "notes": _rows(db, CandidateNote, CandidateNote.candidate_id == c.id),
        "applications": _rows(db, CandidateApplication, CandidateApplication.candidate_id == c.id),
        "stage_history": _rows(db, CandidateStatusHistory, CandidateStatusHistory.application_id.in_(apps)),
        "screenings": _rows(db, Screening, Screening.application_id.in_(apps)),
        "client_submissions": _rows(db, ClientSubmission, ClientSubmission.application_id.in_(apps)),
        "interviews": _rows(db, Interview, Interview.application_id.in_(apps)),
        "interview_feedback": _rows(db, InterviewFeedback, InterviewFeedback.interview_id.in_(interviews)),
        "offers": _rows(db, Offer, Offer.application_id.in_(apps)),
        "messages": _rows(db, Communication, Communication.candidate_id == c.id,
                          skip=("message_id", "in_reply_to", "thread_key", "mailbox_id")),
    }
    audit.record(db, "candidate.data_exported", actor_id=actor.user_id, entity_type="candidate", entity_id=c.id,
                 ip=actor.ip)
    db.commit()
    return out


# --- anonymisation ----------------------------------------------------------------------------
def anonymise(db: DbSession, actor: Principal | None, candidate_id: uuid.UUID, storage: Storage, *,
              reason: str) -> Candidate:
    """Irreversibly remove what identifies the candidate. ``actor`` is None for a retention run
    started by the system on an administrator's instruction (recorded in ``reason``)."""
    c = db.scalar(select(Candidate).where(Candidate.id == candidate_id).with_for_update())
    if c is None:
        raise NotFound("Candidate not found.")
    if c.status == "anonymised":
        raise Conflict("This candidate has already been anonymised.")
    # Profiles merged into this one hold the same person's data.
    merged = list(db.scalars(select(Candidate.id).where(Candidate.merged_into_id == c.id,
                                                        Candidate.status != "anonymised")))
    for other in merged:
        anonymise(db, actor, other, storage, reason=f"{reason} (merged into {c.code})")
    name = c.full_name
    apps = select(CandidateApplication.id).where(CandidateApplication.candidate_id == c.id)

    # Resumes and their files.
    keys = []
    for r in list(db.scalars(select(CandidateResume).where(CandidateResume.candidate_id == c.id))):
        f = db.get(StoredFile, r.file_id)
        db.delete(r)
        db.flush()
        if f is not None and not db.scalar(select(func.count()).select_from(CandidateResume)
                                           .where(CandidateResume.file_id == f.id)):
            keys.append(f.storage_key)
            db.delete(f)
    for model in (CandidateIdentifier, CandidateEmployment, CandidateEducation, CandidateNote):
        db.execute(delete(model).where(model.candidate_id == c.id))
    db.execute(update(CandidateSource).where(CandidateSource.candidate_id == c.id)
               .values(external_id=None, external_url=None, note=None))
    db.execute(update(CandidateConsent).where(CandidateConsent.candidate_id == c.id).values(evidence=None))
    db.execute(update(Communication).where(Communication.candidate_id == c.id).values(
        subject=None, body=REMOVED, to_address=None, invite=None, error=None, review_note=None))
    db.execute(update(Screening).where(Screening.application_id.in_(apps)).values(questions=[], notes=None))
    db.execute(update(ClientSubmission).where(ClientSubmission.application_id.in_(apps))
               .values(profile_summary=REMOVED, client_feedback=None))
    db.execute(update(Interview).where(Interview.application_id.in_(apps)).values(notes=None))
    db.execute(update(InterviewFeedback).where(InterviewFeedback.interview_id.in_(
        select(Interview.id).where(Interview.application_id.in_(apps)))).values(comments=None))
    db.execute(update(Offer).where(Offer.application_id.in_(apps))
               .values(notes=None, decline_reason=None, expected_ctc=None))
    db.execute(update(JoiningRecord).where(JoiningRecord.offer_id.in_(
        select(Offer.id).where(Offer.application_id.in_(apps)))).values(note=None))
    db.execute(update(ApprovalRequest).where(ApprovalRequest.application_id.in_(apps))
               .values(note=None, decision_note=None))
    db.execute(update(CandidateStatusHistory).where(CandidateStatusHistory.application_id.in_(apps))
               .values(reason=None))
    db.execute(update(AIAnalysisResult).where(AIAnalysisResult.entity_type == "candidate",
                                              AIAnalysisResult.entity_id == c.id).values(output=None))
    db.execute(update(DuplicateReviewCase).where(or_(DuplicateReviewCase.candidate_a_id == c.id,
                                                     DuplicateReviewCase.candidate_b_id == c.id))
               .values(reasons=[], review_note=None))
    db.execute(update(DuplicateReviewCase).where(
        or_(DuplicateReviewCase.candidate_a_id == c.id, DuplicateReviewCase.candidate_b_id == c.id),
        DuplicateReviewCase.status.in_(("open", "investigating"))).values(status="superseded"))
    db.execute(update(CandidateMergeHistory).where(or_(CandidateMergeHistory.master_id == c.id,
                                                       CandidateMergeHistory.merged_id == c.id))
               .values(master_snapshot={}, merged_snapshot={}, field_choices={}, conflicts=[], note=None))
    db.execute(update(ImportRow).where(ImportRow.candidate_id == c.id).values(message=None, data=None))
    if name:
        label = f"candidate {c.code}"
        db.execute(update(Notification).where(Notification.title.contains(name))
                   .values(title=func.replace(Notification.title, name, label)))
        db.execute(update(Notification).where(Notification.body.contains(name))
                   .values(body=func.replace(Notification.body, name, label)))

    c.full_name = f"Anonymised candidate {c.code}"
    c.primary_email = c.primary_phone = c.linkedin_url = c.current_location = None
    c.current_employer = c.current_title = c.summary = None
    c.current_ctc = c.expected_ctc = None
    c.notice_days, c.preferred_locations = None, []
    c.do_not_contact, c.status = True, "anonymised"
    c.version += 1
    db.flush()
    db.execute(update(Candidate).where(Candidate.id == c.id).values(search_doc=None))
    audit.record(db, "candidate.anonymised", actor_id=actor.user_id if actor else None, entity_type="candidate",
                 entity_id=c.id, after={"reason": reason[:200], "files_removed": len(keys),
                                        "merged_profiles": len(merged)}, ip=actor.ip if actor else None)
    db.commit()
    for key in keys:  # files go after the commit, so a failed commit never loses a file that is still referenced
        try:
            storage.delete(key)
        except OSError:
            log.warning("anonymised candidate's file could not be removed; the orphan clean-up will retry")
    return c
