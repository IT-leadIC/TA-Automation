"""What each AI task must return. These Pydantic models are sent to the model as a strict JSON
schema (structured outputs) and every reply is validated against them again before use.

All fields are required (nullable where a value may be unknown), so the schema is strict.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SkillMention(_Out):
    name: str = Field(description="Skill, tool, language, protocol or methodology as written, e.g. 'PrimeTime'")
    min_years: float | None = Field(description="Minimum years required, if stated")


class JdExtraction(_Out):
    title: str | None
    exp_min_years: float | None
    exp_max_years: float | None
    ctc_min_lakh: float | None = Field(description="Annual CTC lower bound in lakh rupees, if stated")
    ctc_max_lakh: float | None
    locations: list[str]
    work_mode: Literal["onsite", "hybrid", "remote"] | None
    education: str | None
    notice_max_days: int | None
    domain: str | None = Field(description="One of the VLSI domains listed in the instructions, or null")
    subdomain: str | None = Field(description="One of the subdomains listed in the instructions, or null")
    mandatory_skills: list[SkillMention]
    preferred_skills: list[SkillMention]
    summary: str = Field(description="Two sentences describing the role, without company or person names")


class SkillYears(_Out):
    name: str
    years: float | None


class EmploymentItem(_Out):
    employer: str
    title: str | None
    start: str | None = Field(description="YYYY-MM, or null")
    end: str | None = Field(description="YYYY-MM, or null if current")


class EducationItem(_Out):
    degree: str
    specialisation: str | None
    institute: str | None
    grad_year: int | None


class ResumeExtraction(_Out):
    current_title: str | None
    current_employer: str | None
    total_exp_years: float | None
    relevant_exp_years: float | None = Field(description="Years of VLSI/semiconductor experience")
    domain: str | None
    subdomain: str | None
    skills: list[SkillYears]
    employments: list[EmploymentItem]
    educations: list[EducationItem]
    notice_days: int | None
    summary: str = Field(description="Two or three sentences on the professional profile, no personal data")


class MatchExplanation(_Out):
    recommendation: Literal["strong_review", "review", "weak_match"]
    explanation: str = Field(description="Three to five sentences, job-related facts only")
    strengths: list[str]
    gaps: list[str]


class ScreeningQuestions(_Out):
    questions: list[str] = Field(description="Six to ten questions for a 15-minute recruiter screening call")


class PlatformQuery(_Out):
    platform: Literal["naukri", "linkedin", "weekday"] = Field(description="Where the recruiter runs this search")
    query: str = Field(description="Boolean search string in that platform's syntax (AND, OR, NOT, quotes, brackets)")
    how_to_use: str = Field(description="One or two sentences: which search box or filters to use it with")


class SearchFilter(_Out):
    name: str = Field(description="Filter name, e.g. 'Experience', 'Location', 'Notice period'")
    value: str = Field(description="Suggested setting for the filter")


class SourcingStrategy(_Out):
    summary: str = Field(description="Two or three sentences describing the ideal candidate profile")
    title_variants: list[str] = Field(description="Job titles such candidates use, most common first")
    must_have: list[str] = Field(description="Skills and tools a profile must show")
    nice_to_have: list[str] = Field(description="Skills that make a profile stronger")
    related_terms: list[str] = Field(description="Synonyms, abbreviations and adjacent tools worth searching")
    exclude_terms: list[str] = Field(description="Words that bring in unrelated profiles")
    target_companies: list[str] = Field(
        description="Kinds of companies or well-known semiconductor and VLSI service companies where such people work")
    filters: list[SearchFilter] = Field(description="Platform filters to set")
    queries: list[PlatformQuery] = Field(description="One search string per platform: naukri, linkedin, weekday")
    review_tips: list[str] = Field(description="What to check first when scanning the profiles found")


class MessageDraft(_Out):
    subject: str = Field(description="Email subject line, under 80 characters; empty for chat messages")
    body: str = Field(description="Message text using only the placeholders given, no invented facts")


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic schema made strict for structured outputs: every object closed
    (additionalProperties false) and every property listed as required."""
    schema = model.model_json_schema()

    def walk(node: Any) -> None:
        """``node`` is always a schema here. Property and definition MAPPINGS are walked value by
        value, so a field that happens to be called "title" is never mistaken for metadata."""
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        if node.get("type") == "object" and "properties" in node:
            node["additionalProperties"] = False
            node["required"] = list(node["properties"])
        node.pop("title", None)  # schema metadata, not a field
        node.pop("default", None)
        for key, value in node.items():
            if key in ("properties", "$defs"):
                for sub in value.values():
                    walk(sub)
            elif isinstance(value, dict | list):
                walk(value)

    walk(schema)
    return schema
