"""API models for candidates. Contact and CTC fields may be masked (see privacy.py)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

Availability = Literal["immediate", "serving_notice", "open", "not_looking", "unknown"]
Source = Literal["naukri", "linkedin", "weekday", "referral", "internal", "direct", "other"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CandidateSkillIn(_In):
    skill_id: uuid.UUID
    years: Decimal | None = Field(None, ge=0, le=50, decimal_places=1)


class EmploymentIn(_In):
    employer: str = Field(min_length=1, max_length=200)
    title: str | None = Field(None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    summary: str | None = Field(None, max_length=3000)

    @model_validator(mode="after")
    def _dates(self) -> EmploymentIn:
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("the end date is before the start date")
        return self


class EducationIn(_In):
    degree: str = Field(min_length=1, max_length=120)
    specialisation: str | None = Field(None, max_length=120)
    institute: str | None = Field(None, max_length=200)
    grad_year: int | None = Field(None, ge=1960, le=2100)


class SourceIn(_In):
    source: Source
    external_id: str | None = Field(None, max_length=120)
    external_url: str | None = Field(None, max_length=500, pattern=r"^https?://")
    requirement_id: uuid.UUID | None = None
    note: str | None = Field(None, max_length=300)


_PHONE = r"^[0-9+()\-.\s]{6,25}$"


class _CandidateFields(_In):
    full_name: str = Field(min_length=2, max_length=200)
    primary_email: EmailStr | None = None
    primary_phone: str | None = Field(None, max_length=25, pattern=_PHONE)
    linkedin_url: str | None = Field(None, max_length=300)
    current_location: str | None = Field(None, max_length=120)
    preferred_locations: list[str] = Field(default_factory=list, max_length=10)
    total_exp_years: Decimal | None = Field(None, ge=0, le=50, decimal_places=1)
    relevant_exp_years: Decimal | None = Field(None, ge=0, le=50, decimal_places=1)
    current_employer: str | None = Field(None, max_length=200)
    current_title: str | None = Field(None, max_length=200)
    domain_id: uuid.UUID | None = None
    subdomain_id: uuid.UUID | None = None
    current_ctc: Decimal | None = Field(None, ge=0, le=100_000_000, decimal_places=0)
    expected_ctc: Decimal | None = Field(None, ge=0, le=100_000_000, decimal_places=0)
    notice_days: int | None = Field(None, ge=0, le=365)
    availability: Availability = "unknown"
    summary: str | None = Field(None, max_length=5000)
    owner_recruiter_id: uuid.UUID | None = None
    do_not_contact: bool = False

    @field_validator("preferred_locations")
    @classmethod
    def _locations(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(" ".join(x.split()) for x in v if x.strip()))[:10]


class CandidateCreateIn(_CandidateFields):
    skills: list[CandidateSkillIn] = Field(default_factory=list, max_length=80)
    employments: list[EmploymentIn] = Field(default_factory=list, max_length=30)
    educations: list[EducationIn] = Field(default_factory=list, max_length=10)
    source: SourceIn | None = None
    allow_phone_match: bool = False


class CandidateUpdateIn(_In):
    version: int
    full_name: str | None = Field(None, min_length=2, max_length=200)
    primary_email: EmailStr | None = None
    primary_phone: str | None = Field(None, max_length=25, pattern=_PHONE)
    linkedin_url: str | None = Field(None, max_length=300)
    current_location: str | None = Field(None, max_length=120)
    preferred_locations: list[str] | None = Field(None, max_length=10)
    total_exp_years: Decimal | None = Field(None, ge=0, le=50, decimal_places=1)
    relevant_exp_years: Decimal | None = Field(None, ge=0, le=50, decimal_places=1)
    current_employer: str | None = Field(None, max_length=200)
    current_title: str | None = Field(None, max_length=200)
    domain_id: uuid.UUID | None = None
    subdomain_id: uuid.UUID | None = None
    current_ctc: Decimal | None = Field(None, ge=0, le=100_000_000, decimal_places=0)
    expected_ctc: Decimal | None = Field(None, ge=0, le=100_000_000, decimal_places=0)
    notice_days: int | None = Field(None, ge=0, le=365)
    availability: Availability | None = None
    summary: str | None = Field(None, max_length=5000)
    owner_recruiter_id: uuid.UUID | None = None
    do_not_contact: bool | None = None
    skills: list[CandidateSkillIn] | None = Field(None, max_length=80)
    employments: list[EmploymentIn] | None = Field(None, max_length=30)
    educations: list[EducationIn] | None = Field(None, max_length=10)
    allow_phone_match: bool = False

    @model_validator(mode="after")
    def _required_not_null(self) -> CandidateUpdateIn:
        for name in ("full_name", "availability", "do_not_contact", "preferred_locations"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be empty")
        return self


class AccessOut(BaseModel):
    contact: bool
    compensation: bool
    basis: str


class CandidateSkillOut(BaseModel):
    skill_id: uuid.UUID
    name: str
    category: str
    years: Decimal | None


class EmploymentOut(BaseModel):
    employer: str
    title: str | None
    start_date: date | None
    end_date: date | None
    summary: str | None


class EducationOut(BaseModel):
    degree: str
    specialisation: str | None
    institute: str | None
    grad_year: int | None


class CandidateOut(BaseModel):
    id: uuid.UUID
    code: str
    status: str
    merged_into_id: uuid.UUID | None
    full_name: str
    primary_email: str | None
    primary_phone: str | None
    linkedin_url: str | None
    current_location: str | None
    preferred_locations: list[str]
    total_exp_years: Decimal | None
    relevant_exp_years: Decimal | None
    current_employer: str | None
    current_title: str | None
    domain_id: uuid.UUID | None
    domain_name: str | None
    subdomain_id: uuid.UUID | None
    subdomain_name: str | None
    current_ctc: Decimal | None
    expected_ctc: Decimal | None
    notice_days: int | None
    availability: str
    summary: str | None
    owner_recruiter_id: uuid.UUID | None
    owner_name: str | None
    do_not_contact: bool
    last_verified_at: datetime | None
    created_at: datetime
    updated_at: datetime
    version: int
    skills: list[CandidateSkillOut]
    employments: list[EmploymentOut]
    educations: list[EducationOut]
    access: AccessOut


class CandidateSummaryOut(BaseModel):
    id: uuid.UUID
    code: str
    full_name: str
    current_title: str | None
    current_employer: str | None
    current_location: str | None
    total_exp_years: Decimal | None
    domain_name: str | None
    notice_days: int | None
    availability: str
    skills: list[str]
    primary_email: str | None
    primary_phone: str | None
    owner_name: str | None
    do_not_contact: bool
    has_resume: bool
    updated_at: datetime
    contact_masked: bool


class CandidatePageOut(BaseModel):
    items: list[CandidateSummaryOut]
    total: int


class DuplicateOut(BaseModel):
    candidate_id: uuid.UUID
    code: str
    full_name: str
    kind: str


class SuggestionsOut(BaseModel):
    emails: list[str]
    phones: list[str]
    linkedin_urls: list[str]


class ResumeOut(BaseModel):
    id: uuid.UUID
    version: int
    is_current: bool
    file_name: str
    media_type: str
    size_bytes: int
    scan_status: str
    uploaded_by_name: str | None
    created_at: datetime


class ResumeUploadOut(BaseModel):
    resume: ResumeOut
    text_found: bool
    suggestions: SuggestionsOut


class ResumePreviewOut(BaseModel):
    text_found: bool
    text_excerpt: str
    suggestions: SuggestionsOut


class SourceOut(BaseModel):
    id: uuid.UUID
    source: str
    external_id: str | None
    external_url: str | None
    requirement_id: uuid.UUID | None
    note: str | None
    sourced_by_name: str | None
    sourced_at: datetime


class NoteIn(_In):
    body: str = Field(min_length=1, max_length=5000)
    application_id: uuid.UUID | None = None


class NoteOut(BaseModel):
    id: uuid.UUID
    body: str
    application_id: uuid.UUID | None
    author_name: str | None
    created_at: datetime


class ConsentIn(_In):
    purpose: Literal["recruitment", "talent_pool", "marketing"]
    channel: Literal["email", "phone", "whatsapp", "any"]
    state: Literal["granted", "withdrawn"]
    evidence: str | None = Field(None, max_length=500)


class ConsentOut(BaseModel):
    id: uuid.UUID
    purpose: str
    channel: str
    state: str
    evidence: str | None
    recorded_by_name: str | None
    recorded_at: datetime


class RevealIn(_In):
    reason: str = Field(min_length=5, max_length=300)
