"""The Gemini provider (ADR-027) with a fake HTTP layer: nothing is sent to Google."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.modules.ai.outputs import ScreeningQuestions, SourcingStrategy, strict_json_schema
from app.modules.ai.providers import (
    AIBadOutput,
    AIRefused,
    AIRequest,
    AIUnavailable,
    GeminiProvider,
    _inline_refs,
    parse_gemini,
)

REQ = AIRequest(task="screening.questions", system="sys", document="{}", output_model=ScreeningQuestions,
                model="claude-sonnet-5-5", effort="low", hints={})


def _answer(payload: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"candidates": [{"content": {"parts": [{"text": "thinking...", "thought": True},
                                                  {"text": json.dumps(payload)}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 40}, "modelVersion": "g-x", **extra}


def test_parse_reads_the_answer_and_ignores_thoughts() -> None:
    r = parse_gemini(_answer({"questions": ["Q1", "Q2"]}), REQ, "gemini-flash-latest", 12)
    assert isinstance(r.output, ScreeningQuestions) and r.output.questions == ["Q1", "Q2"]
    assert (r.provider, r.model, r.tokens_in, r.tokens_out, r.cost_usd) == ("gemini", "g-x", 120, 40, 0.0)


@pytest.mark.parametrize(("data", "error"), [
    ({"promptFeedback": {"blockReason": "SAFETY"}}, AIRefused),
    ({"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]}, AIRefused),
    ({"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "{"}]}}]}, AIBadOutput),
    ({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "not json"}]}}]}, AIBadOutput),
    ({"candidates": []}, AIBadOutput),
])
def test_parse_failures(data: dict[str, Any], error: type[Exception]) -> None:
    with pytest.raises(error):
        parse_gemini(data, REQ, "m", 1)


def test_schema_has_no_references() -> None:
    schema = _inline_refs(strict_json_schema(SourcingStrategy))
    assert "$ref" not in json.dumps(schema) and "$defs" not in schema
    assert schema["properties"]["queries"]["items"]["properties"]["platform"]["enum"] == ["naukri", "linkedin",
                                                                                          "weekday"]


def _provider(handler: Any, fallback: str | None = "lite") -> GeminiProvider:
    return GeminiProvider("test-key", "main", client=httpx.Client(transport=httpx.MockTransport(handler)),
                          fallback_model=fallback)


def test_request_shape_and_key_in_header_only() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_answer({"questions": ["Q"]}))

    _provider(handler).run(REQ)
    sent = seen[0]
    assert sent.url.path.endswith("/models/main:generateContent")  # a Claude model name falls back to the default
    assert sent.headers["x-goog-api-key"] == "test-key" and "test-key" not in str(sent.url)
    body = json.loads(sent.content)
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["systemInstruction"]["parts"][0]["text"] == "sys"


def test_busy_model_falls_back_to_the_lighter_one() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if "/models/main:" in request.url.path:
            return httpx.Response(503, json={"error": {"status": "UNAVAILABLE"}})
        return httpx.Response(200, json=_answer({"questions": ["Q"]}))

    assert _provider(handler).run(REQ).output.questions == ["Q"]  # type: ignore[attr-defined]
    assert [c.split("/models/")[1] for c in calls] == ["main:generateContent", "lite:generateContent"]


@pytest.mark.parametrize(("status", "words"), [(401, "API key"), (429, "quota"), (503, "busy"), (400, "process")])
def test_errors_become_plain_messages(status: int, words: str) -> None:
    provider = _provider(lambda _r: httpx.Response(status, json={}), fallback=None)
    with pytest.raises(AIUnavailable, match=words):
        provider.run(REQ)


def test_unreachable_service() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow")

    with pytest.raises(AIUnavailable, match="reached"):
        _provider(handler, fallback=None).run(REQ)
