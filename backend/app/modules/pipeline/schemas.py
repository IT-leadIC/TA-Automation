"""API models for the pipeline."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.pipeline.models import PipelineStage


class PipelineStageOut(BaseModel):
    code: str
    name: str
    category: str
    requires_permission: str | None


def application_stage(s: PipelineStage) -> PipelineStageOut:
    return PipelineStageOut(code=s.code, name=s.name, category=s.category, requires_permission=s.required_permission)


class AddCandidateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_id: uuid.UUID
    origin: Literal["sourced", "rediscovered", "referral", "applied", "added"] = "added"


class MoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    stage: str = Field(min_length=1, max_length=40)
    reason: str | None = Field(None, max_length=500)


class PipelineCandidateOut(BaseModel):
    id: uuid.UUID
    code: str
    full_name: str
    current_title: str | None
    current_employer: str | None
    current_location: str | None
    total_exp_years: Decimal | None
    notice_days: int | None
    do_not_contact: bool


class ApplicationOut(BaseModel):
    id: uuid.UUID
    candidate: PipelineCandidateOut
    stage: PipelineStageOut
    recruiter_name: str | None
    origin: str
    match_score: Decimal | None
    stage_changed_at: datetime
    created_at: datetime


class CandidateApplicationOut(BaseModel):
    id: uuid.UUID
    requirement_id: uuid.UUID
    requirement_code: str
    requirement_title: str
    client_name: str
    requirement_status: str
    requirement_visible: bool
    stage: PipelineStageOut
    recruiter_name: str | None
    origin: str
    stage_changed_at: datetime
    created_at: datetime


class StageHistoryOut(BaseModel):
    from_stage: str | None
    to_stage: str
    reason: str | None
    changed_by_name: str | None
    changed_at: datetime
