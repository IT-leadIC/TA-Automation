"""AI providers behind one interface (ADR-006).

ClaudeProvider: the official ``anthropic`` SDK. Structured output through ``output_config.format``
(a strict JSON schema from the Pydantic model), validated again on receipt; server-side refusal
fallbacks enabled where the model supports them; typed SDK errors mapped to user-facing errors.

MockProvider: deterministic rules, no network. Used by tests, in development, and whenever live AI
is not configured, so every screen works without an API key.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.core.errors import AppError
from app.modules.ai.outputs import (
    JdExtraction,
    MatchExplanation,
    MessageDraft,
    PlatformQuery,
    ResumeExtraction,
    ScreeningQuestions,
    SearchFilter,
    SkillMention,
    SkillYears,
    SourcingStrategy,
    strict_json_schema,
)

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

# US$ per million tokens (input, output). Source: Anthropic price list as of 2026-11; update if changed.
PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    # Gemini free tier: no charge. If LeadIC moves to Google's paid tier, enter its prices here.
    "gemini-flash-latest": (0.0, 0.0),
    "gemini-flash-lite-latest": (0.0, 0.0),
    "gemini-pro-latest": (0.0, 0.0),
}
MODELS = tuple(PRICES)
# Server-side refusal fallbacks exist for these models (not for Haiku).
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AIUnavailable(AppError):
    status_code, code, title = 503, "ai_unavailable", "The AI service is not available right now"


class AIRefused(AppError):
    status_code, code, title = 422, "ai_refused", "The AI service declined this request"


class AIBadOutput(AppError):
    status_code, code, title = 502, "ai_bad_output", "The AI service returned an unusable answer"


@dataclass(frozen=True)
class AIResult:
    output: BaseModel
    provider: str
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int


@dataclass(frozen=True)
class AIRequest:
    task: str
    system: str
    document: str
    output_model: type[BaseModel]
    model: str
    effort: str
    hints: dict[str, Any]  # used only by the mock provider (e.g. known skill names)


class AIProvider(Protocol):
    name: str

    def run(self, req: AIRequest) -> AIResult: ...


def cost_of(model: str, tokens_in: int, tokens_out: int) -> float:
    price_in, price_out = PRICES.get(model, (0.0, 0.0))
    return round((tokens_in * price_in + tokens_out * price_out) / 1_000_000, 6)


class ClaudeProvider:
    name = "anthropic"

    def __init__(self, api_key: str) -> None:
        import anthropic

        self._anthropic = anthropic
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=120.0)

    def run(self, req: AIRequest) -> AIResult:
        a = self._anthropic
        kwargs: dict[str, Any] = {
            "model": req.model,
            "max_tokens": 16000,
            "system": req.system,
            "messages": [{"role": "user", "content": f"<document>\n{req.document}\n</document>"}],
            "output_config": {"effort": req.effort,
                              "format": {"type": "json_schema", "schema": strict_json_schema(req.output_model)}},
        }
        if req.model in _FALLBACK_MODELS:
            kwargs["betas"] = [_FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        started = time.monotonic()
        try:
            response = self._client.beta.messages.create(**kwargs)
        except (a.AuthenticationError, a.PermissionDeniedError) as exc:
            log.error("AI provider rejected the API key or its permissions")
            raise AIUnavailable("The AI service rejected LeadIC's API key. Ask an administrator.") from exc
        except a.RateLimitError as exc:
            raise AIUnavailable("The AI service is busy. Try again in a minute.") from exc
        except a.BadRequestError as exc:
            log.error("AI request rejected: %s", exc.message)
            raise AIUnavailable("The AI service could not process this request.") from exc
        except (a.APIStatusError, a.APIConnectionError) as exc:
            raise AIUnavailable("The AI service could not be reached. Try again later.") from exc
        latency = int((time.monotonic() - started) * 1000)
        return parse_response(response, req, latency)


def parse_response(response: Any, req: AIRequest, latency_ms: int) -> AIResult:
    """Turn an SDK message into a validated result. Checks stop_reason BEFORE reading content."""
    if response.stop_reason == "refusal":
        raise AIRefused()
    if response.stop_reason == "max_tokens":
        raise AIBadOutput("The AI answer was cut off. Try a shorter document.")
    text = next((b.text for b in response.content if getattr(b, "type", None) == "text"), None)
    if text is None:
        raise AIBadOutput()
    try:
        output = req.output_model.model_validate_json(text)
    except ValidationError as exc:
        raise AIBadOutput() from exc
    usage = response.usage
    tokens_in = (usage.input_tokens or 0) + (getattr(usage, "cache_read_input_tokens", 0) or 0)
    tokens_out = usage.output_tokens or 0
    model = response.model or req.model
    return AIResult(output, "anthropic", model, tokens_in, tokens_out, cost_of(model, tokens_in, tokens_out),
                    latency_ms)


# --- Google Gemini (ADR-027) ----------------------------------------------------------------------
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def _inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Gemini's response schema is most reliable without $ref: inline the definitions."""
    defs = schema.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(n) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return walk(dict(defs[node["$ref"].rsplit("/", 1)[-1]]))
        return {k: walk(v) for k, v in node.items()}

    result: dict[str, Any] = walk(schema)
    return result


class GeminiProvider:
    """Google's Gemini API (REST, documented at ai.google.dev): JSON output constrained by the task's schema,
    validated again on receipt. Usage on the free tier costs nothing; cost is recorded as 0."""

    name = "gemini"

    def __init__(self, api_key: str, default_model: str, client: Any | None = None,
                 fallback_model: str | None = None) -> None:
        import httpx

        self._httpx = httpx
        self._key, self._default, self._fallback = api_key, default_model, fallback_model
        self._client = client or httpx.Client(timeout=45.0)

    def run(self, req: AIRequest) -> AIResult:
        model = req.model if req.model.startswith(("gemini", "gemma")) else self._default
        body = {
            "systemInstruction": {"parts": [{"text": req.system}]},
            "contents": [{"role": "user", "parts": [{"text": f"<document>\n{req.document}\n</document>"}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2,
                                 "responseJsonSchema": _inline_refs(strict_json_schema(req.output_model))},
        }
        started = time.monotonic()
        r = self._post(model, body)
        # The free tier's larger models are often overloaded: answer from the lighter model instead.
        if (r is None or r.status_code in (429, 500, 503, 504)) and self._fallback and self._fallback != model:
            log.warning("Gemini model %s busy; using %s", model, self._fallback)
            model = self._fallback
            r = self._post(model, body)
        if r is None:
            raise AIUnavailable("The AI service could not be reached. Try again later.")
        if r.status_code in (401, 403):
            log.error("Gemini rejected the API key or its permissions")
            raise AIUnavailable("The AI service rejected LeadIC's API key. Ask an administrator.")
        if r.status_code == 429:
            raise AIUnavailable("The free AI quota is used up for now. Try again in a minute, or tomorrow.")
        if r.status_code in (500, 503, 504):
            raise AIUnavailable("The AI service is busy right now. Try again in a few minutes.")
        if r.status_code >= 400:
            log.error("Gemini request failed with HTTP %s", r.status_code)
            raise AIUnavailable("The AI service could not process this request.")
        return parse_gemini(r.json(), req, model, int((time.monotonic() - started) * 1000))

    def _post(self, model: str, body: dict[str, Any]) -> Any:
        """The HTTP response, or None when the service could not be reached in time."""
        try:
            return self._client.post(GEMINI_URL.format(model=model), json=body,
                                     headers={"x-goog-api-key": self._key, "Content-Type": "application/json"})
        except self._httpx.HTTPError:
            return None


def parse_gemini(data: dict[str, Any], req: AIRequest, model: str, latency_ms: int) -> AIResult:
    if (data.get("promptFeedback") or {}).get("blockReason"):
        raise AIRefused()
    candidates = data.get("candidates") or []
    if not candidates:
        raise AIBadOutput()
    first = candidates[0]
    reason = first.get("finishReason")
    if reason in ("SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
        raise AIRefused()
    if reason == "MAX_TOKENS":
        raise AIBadOutput("The AI answer was cut off. Try a shorter document.")
    text = "".join(p.get("text", "") for p in (first.get("content") or {}).get("parts", []) if not p.get("thought"))
    try:
        output = req.output_model.model_validate_json(text)
    except ValidationError as exc:
        raise AIBadOutput() from exc
    usage = data.get("usageMetadata") or {}
    return AIResult(output, "gemini", data.get("modelVersion") or model, int(usage.get("promptTokenCount") or 0),
                    int(usage.get("candidatesTokenCount") or 0), 0.0, latency_ms)


# --- mock -----------------------------------------------------------------------------------------
# The en dashes below are deliberate: JDs often write ranges with one ("4 to 8 years" style).
_RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:\+|to|-|–)\s*(\d+(?:\.\d+)?)?\s*(?:years|yrs|yr)", re.I)  # noqa: RUF001
_CTC = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-|to|–)\s*(\d+(?:\.\d+)?)\s*(?:lpa|lakhs?)", re.I)  # noqa: RUF001
_PREFERRED = re.compile(r"\b(preferred|good to have|nice to have|plus|desirable)\b", re.I)
_CITIES = ("Bengaluru", "Bangalore", "Hyderabad", "Chennai", "Pune", "Noida", "Ahmedabad", "Kochi", "Delhi", "Mumbai")


def _mentions(text: str, names: list[str]) -> list[str]:
    found: list[str] = []
    for name in sorted(set(names), key=len, reverse=True):
        seen = {f.lower() for f in found}
        if name.lower() not in seen and re.search(rf"(?<![\w]){re.escape(name)}(?![\w])", text, re.I):
            found.append(name)
    return found


def _first_domain(text: str, hints: dict[str, Any]) -> str | None:
    names: list[str] = hints.get("domain_names", [])
    return next((d for d in names if re.search(rf"\b{re.escape(d)}\b", text, re.I)), None)


class MockProvider:
    """Rule-based stand-in: finds known skill names, year ranges, salary ranges and cities."""

    name = "mock"

    def run(self, req: AIRequest) -> AIResult:
        text, h = req.document, req.hints
        known = list(h.get("skill_names", []))
        out: BaseModel
        if req.output_model is JdExtraction:
            mandatory: list[SkillMention] = []
            preferred: list[SkillMention] = []
            for line in text.splitlines():
                target = preferred if _PREFERRED.search(line) else mandatory
                for name in _mentions(line, known):
                    if name not in {m.name for m in mandatory + preferred}:
                        target.append(SkillMention(name=name, min_years=None))
            exp = _RANGE.search(text)
            ctc = _CTC.search(text)
            out = JdExtraction(
                title=next((ln.strip() for ln in text.splitlines() if ln.strip()), None),
                exp_min_years=float(exp.group(1)) if exp else None,
                exp_max_years=float(exp.group(2)) if exp and exp.group(2) else None,
                ctc_min_lakh=float(ctc.group(1)) if ctc else None, ctc_max_lakh=float(ctc.group(2)) if ctc else None,
                locations=[c for c in _CITIES if re.search(rf"\b{c}\b", text, re.I)],
                work_mode="hybrid" if re.search(r"\bhybrid\b", text, re.I) else
                ("remote" if re.search(r"\bremote\b", text, re.I) else None),
                education=None, notice_max_days=None, domain=_first_domain(text, h),
                subdomain=None, mandatory_skills=mandatory, preferred_skills=preferred,
                summary="Extracted by the built-in rules (no AI service configured).")
        elif req.output_model is ResumeExtraction:
            years = re.search(r"(\d+(?:\.\d+)?)\+?\s*(?:years|yrs)", text, re.I)
            out = ResumeExtraction(
                current_title=None, current_employer=None,
                total_exp_years=float(years.group(1)) if years else None, relevant_exp_years=None,
                domain=_first_domain(text, h),
                subdomain=None, skills=[SkillYears(name=n, years=None) for n in _mentions(text, known)],
                employments=[], educations=[], notice_days=None,
                summary="Extracted by the built-in rules (no AI service configured).")
        elif req.output_model is MatchExplanation:
            facts = json.loads(text)
            overall = float(facts["score"]["overall"])
            missing = facts["score"].get("missing_mandatory", [])
            rec = "strong_review" if overall >= 75 and not missing else "review" if overall >= 50 else "weak_match"
            out = MatchExplanation(
                recommendation=rec,
                explanation=(f"Score {overall:.0f}/100 from the configured weights. "
                             + (f"Missing mandatory skills: {', '.join(missing)}. " if missing else
                                "All mandatory skills are present. ")
                             + "Generated by the built-in rules (no AI service configured)."),
                strengths=[c["label"] for c in facts["score"]["components"] if c["included"] and c["score"] >= 0.8],
                gaps=[f"Missing: {m}" for m in missing])
        elif req.output_model is MessageDraft:
            facts = json.loads(text)
            out = _template_draft(facts)
        elif req.output_model is ScreeningQuestions:
            facts = json.loads(text)
            skills = facts.get("mandatory_skills", [])
            out = ScreeningQuestions(questions=[
                *[f"Tell me about a project where you used {s}. What exactly did you do yourself?" for s in skills],
                f"How many years have you worked in {facts.get('domain') or 'this area'}, and on which nodes or "
                "technologies?",
                "What is your notice period, and can it be shortened?",
                "What are your current and expected annual CTC?",
                f"Are you comfortable working from {', '.join(facts.get('locations') or ['the job location'])}"
                f" ({facts.get('work_mode') or 'as required'})?",
            ])
        elif req.output_model is SourcingStrategy:
            out = SourcingStrategy(
                summary=h.get("summary", "Profiles matching the requirement's title and mandatory skills."),
                title_variants=list(h.get("title_variants", [])), must_have=list(h.get("mandatory", [])),
                nice_to_have=list(h.get("preferred", [])), related_terms=list(h.get("aliases", [])),
                exclude_terms=[], target_companies=[],
                filters=[SearchFilter(name=k, value=v) for k, v in h.get("filters", {}).items()],
                queries=[PlatformQuery(platform=p, query=h.get("boolean", ""),
                                       how_to_use=tip) for p, tip in (
                    ("naukri", "Paste into Resdex 'Any keywords' with Boolean on; set experience and location."),
                    ("linkedin", "Paste into LinkedIn Recruiter 'Keywords'; add titles under 'Job titles'."),
                    ("weekday", "Share with Weekday or paste into its search; import the results they send."))],
                review_tips=["Check the mandatory skills appear in recent projects, not only in a skills list.",
                             "Check notice period and location early."])
        else:  # pragma: no cover - every task has a branch above
            raise AIBadOutput()
        return AIResult(out, "mock", "mock", 0, 0, 0.0, 0)


def _template_draft(facts: dict[str, Any]) -> MessageDraft:
    """A plain, fixed-wording draft (no AI service configured)."""
    title = facts.get("requirement", {}).get("title") or "an opening"
    chat = facts.get("channel") != "email"
    lines = {
        "interview_invite": "I would like to schedule your interview for the {{requirement.title}} role. "
                            "Please confirm that {{interview.date}} at {{interview.time}} works for you.",
        "follow_up": "Following up on my earlier message about the {{requirement.title}} role. "
                     "Please let me know if you would like to discuss it.",
        "screening_invite": "Your profile looks relevant for the {{requirement.title}} role. "
                            "Could we have a short call to discuss it?",
    }
    middle = lines.get(facts.get("purpose", ""), "I came across your profile and think you may be a good fit for "
                       "a {{requirement.title}} role we are hiring for. Would you be open to a short conversation?")
    body = "Hi {{candidate.first_name}},\n\n" + middle + "\n\nRegards,\n{{recruiter.name}}\nLeadIC Design"
    return MessageDraft(subject="" if chat else f"{title} opportunity at LeadIC Design"[:80], body=body)


@lru_cache
def get_provider() -> AIProvider:
    s = get_settings()
    if s.ai_provider == "anthropic" and s.anthropic_api_key:
        return ClaudeProvider(s.anthropic_api_key)
    if s.ai_provider == "gemini" and s.gemini_api_key:
        return GeminiProvider(s.gemini_api_key, s.gemini_model, fallback_model=s.gemini_fallback_model)
    return MockProvider()
