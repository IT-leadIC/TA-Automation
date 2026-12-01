"""AI engine without network or database: redaction, scoring, strict schemas, Claude response
handling (recorded response shapes) and request construction."""

from __future__ import annotations

import json
import uuid
from decimal import Decimal as D
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.modules.ai.outputs import JdExtraction, MatchExplanation, ResumeExtraction, strict_json_schema
from app.modules.ai.providers import (
    AIBadOutput,
    AIRefused,
    AIRequest,
    AIUnavailable,
    ClaudeProvider,
    MockProvider,
    cost_of,
    parse_response,
)
from app.modules.ai.redact import redact
from app.modules.matching import scoring

CV = """PRIYA SHARMA
Senior STA Engineer | priya.sharma@gmail.com | +91 98765 43210 | linkedin.com/in/priyasharma
Address: 12, MG Road, Bengaluru 560 001
DOB: 01-01-1995 | Gender: Female | Marital Status: Single | Religion: -
Current CTC: 24 LPA, Expected: 30 LPA
2019-2023  Acme Semi: 7nm SoC timing closure (PrimeTime, Tempus). Priya led the ECO flow.
Team of 4; average stage age 3 days.
B.Tech ECE, NIT Trichy, 2015"""


# --- redaction --------------------------------------------------------------------------------------
def test_redaction_removes_personal_and_protected_data() -> None:
    r = redact(CV, person_names=["Priya Sharma"])
    for leaked in ("priya", "98765", "linkedin.com", "MG Road", "560", "1995", "Female", "Single", "24 LPA", "Religion"):
        assert leaked.lower() not in r.text.lower(), leaked
    assert "7nm SoC timing closure (PrimeTime, Tempus)" in r.text  # job-related content kept
    assert "2019-2023" in r.text and "NIT Trichy, 2015" in r.text
    assert "average stage age 3 days" in r.text  # "age" without a label is not personal
    assert r.removed["protected_line"] == 2 and r.removed["compensation_line"] == 1
    assert r.removed["name"] == 2


def test_job_descriptions_keep_salary_ranges() -> None:
    jd = "STA Lead, 4-8 yrs, CTC 18-32 LPA, Bengaluru 560103. Apply: hr@acme.com"
    assert "18-32 LPA" in redact(jd, keep_compensation=True).text
    assert "hr@acme.com" not in redact(jd, keep_compensation=True).text


def test_structured_documents_are_not_corrupted() -> None:
    facts = json.dumps({"candidate": {"current_title": "Address decoder designer: ASIC", "name": "Priya Sharma"}})
    r = redact(facts, person_names=["Priya Sharma"], drop_lines=False)
    assert json.loads(r.text)["candidate"]["name"] == "[CANDIDATE]"


# --- scoring ------------------------------------------------------------------------------------------
PT, TCL, INV, UVM = (uuid.uuid4() for _ in range(4))
PD, STA, DV = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
REQ = scoring.RequirementFacts(
    skills=(scoring.RequiredSkill(PT, "PrimeTime", True, True, D(3)),
            scoring.RequiredSkill(TCL, "Tcl", False, True, None),
            scoring.RequiredSkill(INV, "Innovus", True, False, None)),
    exp_min=D(4), exp_max=D(8), domain_id=PD, subdomain_id=STA)


def cand(skills: dict[uuid.UUID, Any], total: Any = None, relevant: Any = None, dom: Any = None, sub: Any = None) -> scoring.CandidateFacts:
    return scoring.CandidateFacts(skills, total, relevant, dom, sub)


def test_strong_candidate() -> None:
    s = scoring.score(REQ, cand({PT: D(5), TCL: None, INV: None}, D(6), D(5), PD, STA))
    assert s.overall == 100.0 and s.missing_mandatory == ()
    assert [c.key for c in s.components if not c.included] == ["preferred_skills"]  # nothing to compare


def test_components_and_reasons() -> None:
    s = scoring.score(REQ, cand({PT: D(2), TCL: None}, D(6), None, DV, None))
    by = {c.key: c for c in s.components}
    assert by["tools"].score == 0.25          # PrimeTime short on years (0.5) + Innovus missing (0)
    assert by["mandatory_skills"].score == 1.0
    assert by["domain"].score == 0.0 and by["domain"].detail == "Different domain"
    assert s.short_on_years == ("PrimeTime",)
    # 40*1 + 10*0.25 + 25*1 + 15*0 over 90 included weight
    assert s.overall == round((40 + 2.5 + 25) / 90 * 100, 1)


@pytest.mark.parametrize(("years", "expected"), [(D(6), 1.0), (D(4), 1.0), (D(3), 0.5), (D(2), 0.0), (D(10), 1.0),
                                                   (D(12), 0.8), (None, 0.5)])
def test_experience_curve(years: Any, expected: float) -> None:
    s = scoring.score(REQ, cand({}, None, years, PD, STA))
    assert next(c for c in s.components if c.key == "experience").score == expected


def test_weights_are_configurable_and_validated() -> None:
    heavy_domain = {**scoring.DEFAULT_WEIGHTS, "domain": 100}
    a = scoring.score(REQ, cand({}, D(6), D(6), PD, STA), heavy_domain)
    b = scoring.score(REQ, cand({}, D(6), D(6), PD, STA))
    assert a.overall > b.overall
    with pytest.raises(ValueError, match="exactly"):
        scoring.validate_weights({"domain": 50})
    with pytest.raises(ValueError, match="between 0 and 100"):
        scoring.validate_weights({**scoring.DEFAULT_WEIGHTS, "domain": -1})


# --- strict schemas ------------------------------------------------------------------------------------
@pytest.mark.parametrize("model", [JdExtraction, ResumeExtraction, MatchExplanation])
def test_output_schemas_are_strict(model: Any) -> None:
    schema = strict_json_schema(model)

    def objects(node: Any) -> list[dict[str, Any]]:
        if isinstance(node, dict):
            found = [node] if node.get("type") == "object" and "properties" in node else []
            return found + [o for v in node.values() for o in objects(v)]
        if isinstance(node, list):
            return [o for v in node for o in objects(v)]
        return []

    objs = objects(schema)
    assert objs
    for o in objs:
        assert o["additionalProperties"] is False
        assert set(o["required"]) == set(o["properties"])


# --- Claude responses (recorded shapes) ------------------------------------------------------------------
def _response(text: str | None, stop: str = "end_turn") -> SimpleNamespace:
    content = [SimpleNamespace(type="text", text=text)] if text is not None else []
    return SimpleNamespace(stop_reason=stop, content=content, model="claude-opus-5-5",
                           usage=SimpleNamespace(input_tokens=3000, output_tokens=1500, cache_read_input_tokens=0))


def _req(model: str = "claude-opus-5-5") -> AIRequest:
    return AIRequest(task="match.explain", system="s", document="{}", output_model=MatchExplanation, model=model,
                     effort="medium", hints={})


GOOD = json.dumps({"recommendation": "review", "explanation": "Fits the STA work.", "strengths": ["PrimeTime"],
                   "gaps": []})


def test_good_response_is_validated_and_costed() -> None:
    r = parse_response(_response(GOOD), _req(), 1234)
    assert r.output.recommendation == "review"  # type: ignore[attr-defined]
    assert r.cost_usd == cost_of("claude-opus-5-5", 3000, 1500) == 0.042


@pytest.mark.parametrize(("text", "stop", "error"), [
    (None, "refusal", AIRefused),                    # checked before content is read
    (GOOD[:20], "max_tokens", AIBadOutput),
    ('{"recommendation": "reject"}', "end_turn", AIBadOutput),  # "reject" is not allowed
    (None, "end_turn", AIBadOutput),
])
def test_bad_responses_are_rejected(text: str | None, stop: str, error: type[Exception]) -> None:
    with pytest.raises(error):
        parse_response(_response(text, stop), _req(), 0)


def test_claude_request_shape_and_error_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    import anthropic

    provider = ClaudeProvider("test-key")
    sent: dict[str, Any] = {}

    def fake_create(**kwargs: Any) -> SimpleNamespace:
        sent.update(kwargs)
        return _response(GOOD)

    monkeypatch.setattr(provider._client.beta.messages, "create", fake_create)
    provider.run(_req("claude-opus-5-5"))
    assert sent["fallbacks"] == "default" and sent["betas"] == ["server-side-fallback-2026-07-01"]
    assert sent["output_config"]["effort"] == "medium"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert sent["messages"][0]["content"].startswith("<document>")

    sent.clear()
    provider.run(_req("claude-haiku-5-5"))
    assert "fallbacks" not in sent  # no server-side fallback for Haiku

    def offline(**_: Any) -> None:
        raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))

    monkeypatch.setattr(provider._client.beta.messages, "create", offline)
    with pytest.raises(AIUnavailable):
        provider.run(_req())


def test_mock_provider_extracts_from_a_jd() -> None:
    jd = "Senior STA Engineer\n4-8 years, 18-32 LPA, Bengaluru, hybrid\nMust have PrimeTime and Tcl\nGood to have: Innovus"
    out = MockProvider().run(AIRequest(task="jd.parse", system="", document=jd, output_model=JdExtraction,
                                       model="mock", effort="low",
                                       hints={"skill_names": ["PrimeTime", "Tcl", "Innovus"], "domain_names": []})).output
    assert isinstance(out, JdExtraction)
    assert [s.name for s in out.mandatory_skills] == ["PrimeTime", "Tcl"]
    assert [s.name for s in out.preferred_skills] == ["Innovus"]
    assert (out.exp_min_years, out.exp_max_years, out.ctc_min_lakh, out.ctc_max_lakh) == (4, 8, 18, 32)
    assert out.locations == ["Bengaluru"] and out.work_mode == "hybrid"


def test_fields_named_title_survive_schema_cleaning() -> None:
    """Regression: the cleaner once deleted real 'title' fields along with schema metadata titles."""
    jd = strict_json_schema(JdExtraction)
    assert "title" in jd["properties"] and "title" in jd["required"]
    employment = next(v for k, v in strict_json_schema(ResumeExtraction)["$defs"].items() if k == "EmploymentItem")
    assert "title" in employment["properties"]
    assert "title" not in jd  # the schema's own metadata title is removed
