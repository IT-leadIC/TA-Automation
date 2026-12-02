"""AI sourcing assistant (ADR-027) against PostgreSQL: what is sent to the AI, what comes back, and that
candidate data never reaches Gemini's free tier unless an administrator allows it."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.modules.ai.models import AIAnalysisResult
from app.modules.ai.providers import AIRequest, AIResult, MockProvider, get_provider
from tests.integration.conftest import sign_in
from tests.integration.test_hiring_flows import RAVI, build_setup

pytestmark = pytest.mark.integration


class FakeGemini:
    """Answers like the built-in rules, but is named "gemini" and remembers what it was sent."""

    name = "gemini"

    def __init__(self) -> None:
        self.sent: list[AIRequest] = []

    def run(self, req: AIRequest) -> AIResult:
        self.sent.append(req)
        r = MockProvider().run(req)
        return AIResult(r.output, "gemini", "gemini-flash-latest", 10, 5, 0.0, 3)


@pytest.fixture
def world(make_user, client: TestClient, db: DbSession) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return build_setup(make_user, client, db)


@pytest.fixture
def gemini(client: TestClient) -> FakeGemini:
    fake = FakeGemini()
    client.app.dependency_overrides[get_provider] = lambda: fake  # type: ignore[attr-defined]
    return fake


def test_assistant_plans_the_search_from_requirement_facts_only(client: TestClient, world: dict[str, Any],
                                                                gemini: FakeGemini, db: DbSession) -> None:
    sign_in(client, RAVI)
    req_id = world["req"]["id"]
    assert client.get(f"/api/v1/requirements/{req_id}/sourcing/assistant").json() is None

    r = client.post(f"/api/v1/requirements/{req_id}/sourcing/assistant")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provider"] == "gemini"
    assert {q["platform"] for q in body["strategy"]["queries"]} == {"naukri", "linkedin", "weekday"}
    assert "PrimeTime" in body["strategy"]["must_have"]

    sent = gemini.sent[0]
    assert sent.task == "sourcing.strategy"
    assert "PrimeTime" in sent.document and "Senior STA Engineer" in sent.document
    assert "Acme Silicon" not in sent.document  # the client's name never leaves LeadIC

    again = client.get(f"/api/v1/requirements/{req_id}/sourcing/assistant").json()
    assert again["strategy"] == body["strategy"]  # shown again without a new AI call
    assert len(gemini.sent) == 1
    assert db.scalars(select(AIAnalysisResult.provider).where(AIAnalysisResult.task == "sourcing.strategy")).one() \
        == "gemini"


def test_candidate_tasks_never_reach_the_free_tier(client: TestClient, world: dict[str, Any],
                                                   gemini: FakeGemini, db: DbSession) -> None:
    sign_in(client, RAVI)
    r = client.post(f"/api/v1/candidates/{world['candidate']['id']}/ai/parse-resume")
    assert r.status_code == 200, r.text
    assert gemini.sent == []  # the built-in rules answered instead
    providers = set(db.scalars(select(AIAnalysisResult.provider).where(AIAnalysisResult.task == "resume.parse")))
    assert providers == {"mock"}
