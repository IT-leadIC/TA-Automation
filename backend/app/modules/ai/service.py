"""Run an AI task: settings and budget checks, redaction, provider call, record.

Every AI call in the application goes through ``run_task``, so the controls in docs/01 §6
(per-task switch, model choice, budget cap, redaction, audit record) cannot be bypassed.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from app.core.clock import BUSINESS_TZ, utcnow
from app.core.config import get_settings
from app.core.errors import AppError
from app.modules.ai.models import AIAnalysisResult
from app.modules.ai.prompts import PROMPTS
from app.modules.ai.providers import (
    MODELS,
    AIBadOutput,
    AIProvider,
    AIRefused,
    AIRequest,
    AIUnavailable,
    MockProvider,
)
from app.modules.ai.redact import Redacted
from app.modules.identity.models import SystemSetting

SETTINGS_KEY = "ai"
TASKS = ("jd.parse", "resume.parse", "match.explain", "message.draft", "screening.questions", "sourcing.strategy")
# Tasks whose input contains candidate data. With Gemini's free tier they use the built-in rules unless
# GEMINI_CANDIDATE_DATA is switched on after LeadIC approves Google's data terms (ADR-027).
CANDIDATE_TASKS = frozenset({"resume.parse", "match.explain", "message.draft"})
EFFORTS = ("low", "medium", "high")


class TaskSettings(BaseModel):
    enabled: bool = True
    model: str = "claude-opus-5-5"
    effort: str = "low"


def _default_tasks() -> dict[str, TaskSettings]:
    return {
        "jd.parse": TaskSettings(effort="low"),
        "resume.parse": TaskSettings(effort="low"),
        "match.explain": TaskSettings(effort="medium"),
        "message.draft": TaskSettings(model="claude-sonnet-5-5", effort="low"),
        "screening.questions": TaskSettings(model="claude-sonnet-5-5", effort="low"),
        "sourcing.strategy": TaskSettings(model="claude-sonnet-5-5", effort="medium"),
    }


class AISettings(BaseModel):
    monthly_budget_usd: float = Field(50.0, ge=0, le=100_000)
    tasks: dict[str, TaskSettings] = Field(default_factory=_default_tasks)

    @field_validator("tasks")
    @classmethod
    def _add_new_tasks(cls, tasks: dict[str, TaskSettings]) -> dict[str, TaskSettings]:
        """Settings saved before a task existed get that task's default."""
        return {**_default_tasks(), **tasks}

    def task(self, name: str) -> TaskSettings:
        return self.tasks.get(name, TaskSettings())


class AIDisabled(AppError):
    status_code, code, title = 409, "ai_disabled", "This AI feature is switched off"


class AIBudgetExceeded(AppError):
    status_code, code, title = 429, "ai_budget_exceeded", "This month's AI budget has been used"


def load_settings(db: DbSession) -> AISettings:
    row = db.get(SystemSetting, SETTINGS_KEY)
    return AISettings.model_validate(row.value) if row else AISettings()


def save_settings(db: DbSession, settings: AISettings, actor_id: uuid.UUID) -> AISettings:
    for name, t in settings.tasks.items():
        if name not in TASKS or t.model not in MODELS or t.effort not in EFFORTS:
            raise AppError(f"Invalid settings for {name}.")
    row = db.get(SystemSetting, SETTINGS_KEY)
    if row is None:
        db.add(SystemSetting(key=SETTINGS_KEY, value=settings.model_dump(), updated_by=actor_id))
    else:
        row.value, row.updated_by = settings.model_dump(), actor_id
    return settings


def month_start() -> datetime:
    now = utcnow().astimezone(BUSINESS_TZ)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def spent_this_month(db: DbSession) -> Decimal:
    return db.scalar(select(func.coalesce(func.sum(AIAnalysisResult.cost_usd), 0))
                     .where(AIAnalysisResult.created_at >= month_start())) or Decimal(0)


@dataclass(frozen=True)
class TaskOutcome:
    output: BaseModel
    record: AIAnalysisResult


def run_task(db: DbSession, provider: AIProvider, *, task: str, document: Redacted, output_model: type[BaseModel],
             entity_type: str, entity_id: uuid.UUID, related_id: uuid.UUID | None, actor_id: uuid.UUID,
             prompt_vars: dict[str, str] | None = None, hints: dict[str, Any] | None = None) -> TaskOutcome:
    """``document`` must already be redacted (the type makes that explicit at every call site)."""
    settings = load_settings(db)
    ts = settings.task(task)
    if not ts.enabled:
        raise AIDisabled()
    if provider.name == "gemini" and task in CANDIDATE_TASKS and not get_settings().gemini_candidate_data:
        provider = MockProvider()  # candidate data never goes to the free tier without approval
    if provider.name != "mock" and spent_this_month(db) >= Decimal(str(settings.monthly_budget_usd)):
        raise AIBudgetExceeded("Ask an administrator to raise the monthly AI budget, or wait until next month.")
    prompt = PROMPTS[task]
    system = prompt.system.format(**(prompt_vars or {}))
    record = AIAnalysisResult(task=task, entity_type=entity_type, entity_id=entity_id, related_id=related_id,
                              provider=provider.name, model=ts.model if provider.name != "mock" else "mock",
                              prompt_version=prompt.version,
                              input_sha256=hashlib.sha256(document.text.encode("utf-8")).digest(),
                              redactions=document.removed, output=None, status="error", requested_by=actor_id)
    try:
        result = provider.run(AIRequest(task=task, system=system, document=document.text, output_model=output_model,
                                        model=ts.model, effort=ts.effort, hints=hints or {}))
    except AIRefused:
        record.status, record.error_code = "refused", "refusal"
        _save(db, record)
        raise
    except (AIUnavailable, AIBadOutput) as exc:
        record.error_code = exc.code
        _save(db, record)
        raise
    record.status, record.output = "success", result.output.model_dump(mode="json")
    record.model, record.tokens_in, record.tokens_out = result.model, result.tokens_in, result.tokens_out
    record.cost_usd, record.latency_ms = Decimal(str(result.cost_usd)), result.latency_ms
    _save(db, record)
    return TaskOutcome(result.output, record)


def _save(db: DbSession, record: AIAnalysisResult) -> None:
    """Calls are recorded even when the caller's request then fails (cost was still incurred)."""
    db.add(record)
    db.commit()


def usage_summary(db: DbSession) -> dict[str, Any]:
    rows = db.execute(select(AIAnalysisResult.task, AIAnalysisResult.status, func.count(),
                             func.coalesce(func.sum(AIAnalysisResult.cost_usd), 0))
                      .where(AIAnalysisResult.created_at >= month_start())
                      .group_by(AIAnalysisResult.task, AIAnalysisResult.status)).all()
    by_task: dict[str, dict[str, Any]] = {}
    for task, status, count, cost in rows:
        entry = by_task.setdefault(task, {"calls": 0, "failed": 0, "cost_usd": 0.0})
        entry["calls"] += count
        entry["failed"] += count if status != "success" else 0
        entry["cost_usd"] += float(cost)
    return {"month_start": month_start().date().isoformat(), "spent_usd": float(spent_this_month(db)),
            "by_task": by_task}
