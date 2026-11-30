"""API models for /api/v1/requirements."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Status = Literal["draft", "active", "on_hold", "closed", "cancelled"]
Priority = Literal["low", "medium", "high", "critical"]
WorkMode = Literal["onsite", "hybrid", "remote"]
EmploymentType = Literal["full_time", "contract", "contract_to_hire"]
Importance = Literal["mandatory", "preferred"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SkillReqIn(_In):
    skill_id: uuid.UUID
    importance: Importance
    min_years: Decimal | None = Field(None, ge=0, le=40, decimal_places=1)


class _RequirementFields(_In):
    title: str = Field(min_length=3, max_length=200)
    client_id: uuid.UUID
    priority: Priority = "medium"
    domain_id: uuid.UUID | None = None
    subdomain_id: uuid.UUID | None = None
    exp_min: Decimal | None = Field(None, ge=0, le=50, decimal_places=1)
    exp_max: Decimal | None = Field(None, ge=0, le=50, decimal_places=1)
    ctc_min: Decimal | None = Field(None, ge=0, le=100_000_000, decimal_places=0)
    ctc_max: Decimal | None = Field(None, ge=0, le=100_000_000, decimal_places=0)
    locations: list[str] = Field(default_factory=list, max_length=15)
    work_mode: WorkMode = "onsite"
    employment_type: EmploymentType = "full_time"
    vacancies: int = Field(1, ge=1, le=500)
    notice_max_days: int | None = Field(None, ge=0, le=365)
    education: str | None = Field(None, max_length=300)
    deadline: date | None = None
    sourcing_target: int | None = Field(None, ge=0, le=10_000)
    jd_text: str | None = Field(None, max_length=60_000)
    internal_notes: str | None = Field(None, max_length=5_000)

    @field_validator("locations")
    @classmethod
    def _clean_locations(cls, v: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(" ".join(x.split()) for x in v if x.strip()))
        if any(len(x) > 100 for x in cleaned):
            raise ValueError("each location must be at most 100 characters")
        return cleaned


def _unique_skills(skills: list[SkillReqIn] | None) -> None:
    if skills is not None and len({s.skill_id for s in skills}) != len(skills):
        raise ValueError("each skill can be listed only once")


class RequirementCreateIn(_RequirementFields):
    skills: list[SkillReqIn] = Field(default_factory=list, max_length=60)

    @model_validator(mode="after")
    def _check(self) -> RequirementCreateIn:
        _unique_skills(self.skills)
        return self


class RequirementUpdateIn(_In):
    """Partial update: only the fields sent are changed. ``version`` detects edit conflicts."""

    version: int
    title: str | None = Field(None, min_length=3, max_length=200)
    client_id: uuid.UUID | None = None
    priority: Priority | None = None
    domain_id: uuid.UUID | None = None
    subdomain_id: uuid.UUID | None = None
    exp_min: Decimal | None = Field(None, ge=0, le=50, decimal_places=1)
    exp_max: Decimal | None = Field(None, ge=0, le=50, decimal_places=1)
    ctc_min: Decimal | None = Field(None, ge=0, le=100_000_000, decimal_places=0)
    ctc_max: Decimal | None = Field(None, ge=0, le=100_000_000, decimal_places=0)
    locations: list[str] | None = Field(None, max_length=15)
    work_mode: WorkMode | None = None
    employment_type: EmploymentType | None = None
    vacancies: int | None = Field(None, ge=1, le=500)
    notice_max_days: int | None = Field(None, ge=0, le=365)
    education: str | None = Field(None, max_length=300)
    deadline: date | None = None
    sourcing_target: int | None = Field(None, ge=0, le=10_000)
    jd_text: str | None = Field(None, max_length=60_000)
    internal_notes: str | None = Field(None, max_length=5_000)
    skills: list[SkillReqIn] | None = Field(None, max_length=60)

    @model_validator(mode="after")
    def _check(self) -> RequirementUpdateIn:
        _unique_skills(self.skills)
        for required in ("title", "client_id", "priority", "work_mode", "employment_type", "vacancies"):
            if required in self.model_fields_set and getattr(self, required) is None:
                raise ValueError(f"{required} cannot be empty")
        return self


class StatusChangeIn(_In):
    status: Status
    reason: str | None = Field(None, max_length=500)


class AssignIn(_In):
    recruiter_id: uuid.UUID
    is_lead: bool = False
    sourcing_target: int | None = Field(None, ge=0, le=10_000)
    submission_target: int | None = Field(None, ge=0, le=10_000)


class AssignmentUpdateIn(_In):
    is_lead: bool | None = None
    sourcing_target: int | None = Field(None, ge=0, le=10_000)
    submission_target: int | None = Field(None, ge=0, le=10_000)


class SkillReqOut(BaseModel):
    skill_id: uuid.UUID
    name: str
    category: str
    importance: str
    min_years: Decimal | None


class AssignmentOut(BaseModel):
    id: uuid.UUID
    recruiter_id: uuid.UUID
    recruiter_name: str
    is_lead: bool
    sourcing_target: int | None
    submission_target: int | None
    assigned_at: datetime
    unassigned_at: datetime | None


class DocumentOut(BaseModel):
    id: uuid.UUID
    file_name: str
    media_type: str
    size_bytes: int
    scan_status: str
    uploaded_by_name: str | None
    created_at: datetime


class RequirementSummaryOut(BaseModel):
    id: uuid.UUID
    code: str
    title: str
    client_id: uuid.UUID
    client_name: str
    status: str
    priority: str
    domain_name: str | None
    vacancies: int
    deadline: date | None
    recruiters: list[str]
    created_at: datetime
    activated_at: datetime | None


class RequirementPageOut(BaseModel):
    items: list[RequirementSummaryOut]
    total: int


class RequirementOut(BaseModel):
    id: uuid.UUID
    code: str
    title: str
    client_id: uuid.UUID
    client_name: str
    status: str
    priority: str
    domain_id: uuid.UUID | None
    domain_name: str | None
    subdomain_id: uuid.UUID | None
    subdomain_name: str | None
    exp_min: Decimal | None
    exp_max: Decimal | None
    ctc_min: Decimal | None
    ctc_max: Decimal | None
    currency: str
    locations: list[str]
    work_mode: str
    employment_type: str
    vacancies: int
    notice_max_days: int | None
    education: str | None
    deadline: date | None
    sourcing_target: int | None
    jd_text: str | None
    internal_notes: str | None
    skills: list[SkillReqOut]
    assignments: list[AssignmentOut]
    documents: list[DocumentOut]
    created_by_name: str | None
    created_at: datetime
    activated_at: datetime | None
    closed_at: datetime | None
    version: int


class HistoryOut(BaseModel):
    from_status: str | None
    to_status: str
    reason: str | None
    changed_by_name: str | None
    changed_at: datetime


class AssignableUserOut(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str
    roles: list[str]


class UploadOut(BaseModel):
    document: DocumentOut
    extracted_text: str
    applied_to_requirement: bool
    version: int
