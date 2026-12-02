"""AI-assisted matching: /requirements/{id}/matches, AI parsing, AI and scoring settings."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from app.core import audit
from app.core.config import get_settings
from app.core.errors import Unprocessable
from app.modules.ai import service as ai
from app.modules.ai.outputs import JdExtraction, ResumeExtraction
from app.modules.ai.providers import MODELS, PRICES, AIProvider, get_provider
from app.modules.identity.deps import DbDep, require_permission
from app.modules.identity.principal import Principal
from app.modules.matching import scoring, service
from app.modules.matching.service import MappedSkill, MatchRow

router = APIRouter(tags=["matching"])

CanViewCandidates = Annotated[Principal, Depends(require_permission("candidate.view"))]
CanManageReq = Annotated[Principal, Depends(require_permission("requirement.manage"))]
CanEditCandidate = Annotated[Principal, Depends(require_permission("candidate.edit"))]
CanManageAI = Annotated[Principal, Depends(require_permission("ai.manage"))]
ProviderDep = Annotated[AIProvider, Depends(get_provider)]


class AIMeta(BaseModel):
    provider: str
    model: str
    live: bool  # False = built-in rules, no AI service called
    prompt_version: str
    cost_usd: Decimal


def _meta(record: Any) -> AIMeta:
    return AIMeta(provider=record.provider, model=record.model, live=record.provider != "mock",
                  prompt_version=record.prompt_version, cost_usd=record.cost_usd)


class MappedSkillOut(BaseModel):
    skill_id: uuid.UUID
    name: str
    category: str
    importance: str | None
    years: float | None


def _skills(items: list[MappedSkill]) -> list[MappedSkillOut]:
    return [MappedSkillOut(skill_id=s.skill_id, name=s.name, category=s.category, importance=s.importance,
                           years=s.years) for s in items]


class JdSuggestionOut(BaseModel):
    ai: AIMeta
    extraction: JdExtraction
    skills: list[MappedSkillOut]
    unknown_skills: list[str]
    domain_id: uuid.UUID | None
    subdomain_id: uuid.UUID | None


class ResumeSuggestionOut(BaseModel):
    ai: AIMeta
    extraction: ResumeExtraction
    skills: list[MappedSkillOut]
    unknown_skills: list[str]
    domain_id: uuid.UUID | None
    subdomain_id: uuid.UUID | None


class ComponentOut(BaseModel):
    key: str
    label: str
    weight: float
    score: float
    included: bool
    detail: str


class ScoreOut(BaseModel):
    overall: float
    components: list[ComponentOut]
    matched_mandatory: list[str]
    missing_mandatory: list[str]
    matched_preferred: list[str]
    missing_preferred: list[str]
    short_on_years: list[str]


def score_out(s: scoring.Score) -> ScoreOut:
    return ScoreOut(overall=s.overall, components=[ComponentOut(**c.__dict__) for c in s.components],
                    matched_mandatory=list(s.matched_mandatory), missing_mandatory=list(s.missing_mandatory),
                    matched_preferred=list(s.matched_preferred), missing_preferred=list(s.missing_preferred),
                    short_on_years=list(s.short_on_years))


class PastApplicationOut(BaseModel):
    requirement_code: str
    requirement_title: str
    client_name: str
    stage_name: str
    stage_category: str
    when: datetime


class MatchOut(BaseModel):
    candidate_id: uuid.UUID
    code: str
    full_name: str
    current_title: str | None
    current_employer: str | None
    current_location: str | None
    total_exp_years: Decimal | None
    notice_days: int | None
    availability: str
    score: ScoreOut
    flags: list[str]
    history: list[PastApplicationOut]


class MatchListOut(BaseModel):
    items: list[MatchOut]
    considered: int
    weights: dict[str, float]
    weights_version: int


class ExplanationOut(BaseModel):
    ai: AIMeta
    recommendation: str
    explanation: str
    strengths: list[str]
    gaps: list[str]
    score: ScoreOut


class TaskSettingsIO(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    model: str
    effort: str


class AISettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    monthly_budget_usd: float = Field(ge=0, le=100_000)
    tasks: dict[str, TaskSettingsIO]


class AISettingsOut(AISettingsIn):
    live_provider: bool
    provider: str  # "anthropic", "gemini" or "mock"
    candidate_data_to_ai: bool  # False with Gemini's free tier unless GEMINI_CANDIDATE_DATA is set (ADR-027)
    models: list[dict[str, Any]]
    spent_this_month_usd: float


class WeightsIO(BaseModel):
    model_config = ConfigDict(extra="forbid")
    weights: dict[str, float]


class WeightsOut(WeightsIO):
    version: int
    labels: dict[str, str]


def _match_out(r: MatchRow) -> MatchOut:
    c = r.candidate
    return MatchOut(candidate_id=c.id, code=c.code, full_name=c.full_name, current_title=c.current_title,
                    current_employer=c.current_employer, current_location=c.current_location,
                    total_exp_years=c.total_exp_years, notice_days=c.notice_days, availability=c.availability,
                    score=score_out(r.score), flags=list(r.flags),
                    history=[PastApplicationOut(**h.__dict__) for h in r.history[:5]])


# --- matching ----------------------------------------------------------------------------------------
@router.get("/requirements/{requirement_id}/matches")
def matches(requirement_id: uuid.UUID, principal: CanViewCandidates, db: DbDep,
            limit: Annotated[int, Query(ge=1, le=100)] = 50) -> MatchListOut:
    rows, profile, considered = service.rediscover(db, principal, requirement_id, limit)
    return MatchListOut(items=[_match_out(r) for r in rows], considered=considered, weights=profile.weights,
                        weights_version=profile.version)


@router.post("/requirements/{requirement_id}/matches/{candidate_id}/explain")
def explain(requirement_id: uuid.UUID, candidate_id: uuid.UUID, principal: CanViewCandidates, db: DbDep,
            provider: ProviderDep) -> ExplanationOut:
    out, s, record = service.explain(db, provider, principal, requirement_id, candidate_id)
    return ExplanationOut(ai=_meta(record), recommendation=out.recommendation, explanation=out.explanation,
                          strengths=out.strengths, gaps=out.gaps, score=score_out(s))


@router.post("/requirements/{requirement_id}/ai/parse-jd")
def parse_jd(requirement_id: uuid.UUID, actor: CanManageReq, db: DbDep, provider: ProviderDep) -> JdSuggestionOut:
    r = service.parse_jd(db, provider, actor, requirement_id)
    return JdSuggestionOut(ai=_meta(r["record"]), extraction=r["extraction"], skills=_skills(r["skills"]),
                           unknown_skills=r["unknown_skills"], domain_id=r["domain_id"], subdomain_id=r["subdomain_id"])


@router.post("/candidates/{candidate_id}/ai/parse-resume")
def parse_resume(candidate_id: uuid.UUID, actor: CanEditCandidate, db: DbDep,
                 provider: ProviderDep) -> ResumeSuggestionOut:
    r = service.parse_resume(db, provider, actor, candidate_id)
    return ResumeSuggestionOut(ai=_meta(r["record"]), extraction=r["extraction"], skills=_skills(r["skills"]),
                               unknown_skills=r["unknown_skills"], domain_id=r["domain_id"],
                               subdomain_id=r["subdomain_id"])


# --- administration ------------------------------------------------------------------------------------
def _settings_out(db: DbDep, s: ai.AISettings, provider: AIProvider) -> AISettingsOut:
    return AISettingsOut(
        monthly_budget_usd=s.monthly_budget_usd,
        tasks={name: TaskSettingsIO(**s.task(name).model_dump()) for name in ai.TASKS},
        live_provider=provider.name != "mock", provider=provider.name,
        candidate_data_to_ai=provider.name == "anthropic" or (provider.name == "gemini"
                                                               and get_settings().gemini_candidate_data),
        models=[{"id": m, "input_per_million_usd": PRICES[m][0], "output_per_million_usd": PRICES[m][1]}
                for m in MODELS if m.startswith("gemini") == (provider.name == "gemini")],
        spent_this_month_usd=float(ai.spent_this_month(db)))


@router.get("/admin/ai/settings")
def get_ai_settings(_: CanManageAI, db: DbDep, provider: ProviderDep) -> AISettingsOut:
    return _settings_out(db, ai.load_settings(db), provider)


@router.put("/admin/ai/settings")
def put_ai_settings(body: AISettingsIn, actor: CanManageAI, db: DbDep, provider: ProviderDep) -> AISettingsOut:
    if set(body.tasks) - set(ai.TASKS):
        raise Unprocessable("Unknown AI task in settings.")
    try:
        settings = ai.save_settings(db, ai.AISettings.model_validate(body.model_dump()), actor.user_id)
    except ValueError as exc:
        raise Unprocessable(str(exc)) from exc
    audit.record(db, "ai.settings_changed", actor_id=actor.user_id, entity_type="settings", entity_id=None,
                 after={"budget": body.monthly_budget_usd,
                        "tasks": {k: v.model_dump() for k, v in body.tasks.items()}}, ip=actor.ip)
    db.commit()
    return _settings_out(db, settings, provider)


@router.get("/admin/ai/usage")
def ai_usage(_: CanManageAI, db: DbDep) -> dict[str, Any]:
    return ai.usage_summary(db)


@router.get("/admin/scoring-profile")
def get_weights(_: CanViewCandidates, db: DbDep) -> WeightsOut:
    p = service.current_profile(db)
    return WeightsOut(weights=p.weights, version=p.version, labels=scoring.LABELS)


@router.put("/admin/scoring-profile")
def put_weights(body: WeightsIO, actor: CanManageAI, db: DbDep) -> WeightsOut:
    try:
        p = service.save_profile(db, body.weights, actor.user_id)
    except ValueError as exc:
        raise Unprocessable(str(exc)) from exc
    audit.record(db, "ai.weights_changed", actor_id=actor.user_id, entity_type="scoring_profile", entity_id=p.id,
                 after={"version": p.version, "weights": p.weights}, ip=actor.ip)
    db.commit()
    return WeightsOut(weights=p.weights, version=p.version, labels=scoring.LABELS)
