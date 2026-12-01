"""Scoring profiles, requirement/candidate facts, rediscovery, and AI parsing/explanations."""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.orm import Session as DbSession

from app.core.clock import utcnow
from app.core.errors import NotFound
from app.modules.ai import service as ai
from app.modules.ai.models import ScoringProfile
from app.modules.ai.outputs import JdExtraction, MatchExplanation, ResumeExtraction
from app.modules.ai.providers import AIProvider
from app.modules.ai.redact import redact
from app.modules.clients.models import Client
from app.modules.identity.principal import Principal
from app.modules.matching import scoring
from app.modules.pipeline.models import CandidateApplication, PipelineStage
from app.modules.requirements import service as requirements
from app.modules.requirements.models import JobRequirement
from app.modules.talent.models import Candidate, CandidateResume, CandidateSkill
from app.modules.taxonomy.models import Skill, SkillAlias, VlsiDomain
from app.modules.taxonomy.service import normalise

STALE_AFTER = timedelta(days=180)
POOL_LIMIT = 500


# --- scoring profile -------------------------------------------------------------------------------
def current_profile(db: DbSession) -> ScoringProfile:
    profile = db.scalar(select(ScoringProfile).where(ScoringProfile.is_default.is_(True)))
    if profile is None:
        profile = ScoringProfile(version=1, weights=dict(scoring.DEFAULT_WEIGHTS), is_default=True)
        db.add(profile)
        db.commit()
    return profile


def save_profile(db: DbSession, weights: dict[str, float], actor_id: uuid.UUID) -> ScoringProfile:
    weights = scoring.validate_weights(weights)
    old = current_profile(db)
    db.execute(update(ScoringProfile).where(ScoringProfile.id == old.id).values(is_default=False))
    new = ScoringProfile(version=old.version + 1, weights=weights, is_default=True, created_by=actor_id)
    db.add(new)
    return new


# --- facts -------------------------------------------------------------------------------------------
def requirement_facts(req: JobRequirement) -> scoring.RequirementFacts:
    return scoring.RequirementFacts(
        skills=tuple(scoring.RequiredSkill(s.skill_id, s.skill.name, s.skill.category == "tool",
                                           s.importance == "mandatory", s.min_years) for s in req.skills),
        exp_min=req.exp_min, exp_max=req.exp_max, domain_id=req.domain_id, subdomain_id=req.subdomain_id)


def candidate_facts(db: DbSession, candidates: list[Candidate]) -> dict[uuid.UUID, scoring.CandidateFacts]:
    skills: dict[uuid.UUID, dict[uuid.UUID, Decimal | None]] = defaultdict(dict)
    for cid, sid, years in db.execute(select(CandidateSkill.candidate_id, CandidateSkill.skill_id, CandidateSkill.years)
                                      .where(CandidateSkill.candidate_id.in_([c.id for c in candidates]))):
        skills[cid][sid] = years
    return {c.id: scoring.CandidateFacts(skills[c.id], c.total_exp_years, c.relevant_exp_years, c.domain_id,
                                         c.subdomain_id) for c in candidates}


def score_pair(db: DbSession, req: JobRequirement, candidate: Candidate) -> tuple[scoring.Score, ScoringProfile]:
    profile = current_profile(db)
    facts = candidate_facts(db, [candidate])[candidate.id]
    return scoring.score(requirement_facts(req), facts, profile.weights), profile


# --- rediscovery -----------------------------------------------------------------------------------
@dataclass(frozen=True)
class PastApplication:
    requirement_code: str
    requirement_title: str
    client_name: str
    stage_name: str
    stage_category: str
    when: Any


@dataclass(frozen=True)
class MatchRow:
    candidate: Candidate
    score: scoring.Score
    flags: tuple[str, ...]
    history: tuple[PastApplication, ...]


def rediscover(db: DbSession, principal: Principal, requirement_id: uuid.UUID, limit: int) -> tuple[
        list[MatchRow], ScoringProfile, int]:
    """Candidates from the LeadIC database ranked for a requirement (spec section 7: internal first).
    Already-in-pipeline candidates are excluded. Returns (rows, profile, candidates considered)."""
    req = requirements.get_visible(db, principal, requirement_id)
    facts = requirement_facts(req)
    skill_ids = [s.skill_id for s in facts.skills]
    in_pipeline = select(CandidateApplication.candidate_id).where(CandidateApplication.requirement_id == req.id)
    plausible = [Candidate.domain_id == req.domain_id] if req.domain_id else []
    if skill_ids:
        plausible.append(exists().where(CandidateSkill.candidate_id == Candidate.id,
                                        CandidateSkill.skill_id.in_(skill_ids)))
    if req.title:
        plausible.append(Candidate.search_doc.op("@@")(func.plainto_tsquery("simple", req.title)))
    if not plausible:
        return [], current_profile(db), 0
    pool = list(db.scalars(select(Candidate).where(Candidate.status == "active", Candidate.id.notin_(in_pipeline),
                                                   or_(*plausible))
                           .order_by(Candidate.updated_at.desc()).limit(POOL_LIMIT)))
    profile = current_profile(db)
    all_facts = candidate_facts(db, pool)
    scored = sorted(((c, scoring.score(facts, all_facts[c.id], profile.weights)) for c in pool),
                    key=lambda x: (-x[1].overall, x[0].full_name))[:limit]
    history = _history(db, [c.id for c, _ in scored])
    now = utcnow()
    rows = []
    for c, s in scored:
        flags = []
        if c.do_not_contact:
            flags.append("do_not_contact")
        if c.availability == "not_looking":
            flags.append("not_looking")
        if req.notice_max_days is not None and c.notice_days is not None and c.notice_days > req.notice_max_days:
            flags.append("notice_too_long")
        if c.last_verified_at is None or now - c.last_verified_at > STALE_AFTER:
            flags.append("details_not_verified")
        if any(h.stage_name and h.stage_category == "closed_negative" and "offer" in h.stage_name.lower()
               for h in history.get(c.id, [])):
            flags.append("declined_offer_before")
        rows.append(MatchRow(c, s, tuple(flags), tuple(history.get(c.id, []))))
    return rows, profile, len(pool)


def _history(db: DbSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, list[PastApplication]]:
    out: dict[uuid.UUID, list[PastApplication]] = defaultdict(list)
    if not ids:
        return out
    rows = db.execute(select(CandidateApplication.candidate_id, JobRequirement.code, JobRequirement.title, Client.name,
                             PipelineStage.name, PipelineStage.category, CandidateApplication.stage_changed_at)
                      .join(JobRequirement, JobRequirement.id == CandidateApplication.requirement_id)
                      .join(Client, Client.id == JobRequirement.client_id)
                      .join(PipelineStage, PipelineStage.id == CandidateApplication.stage_id)
                      .where(CandidateApplication.candidate_id.in_(ids))
                      .order_by(CandidateApplication.stage_changed_at.desc()))
    for cid, code, title, client, stage, category, when in rows:
        out[cid].append(PastApplication(code, title, client, stage, category, when))
    return out


# --- AI: JD and resume parsing -------------------------------------------------------------------------
def _domain_vocab(db: DbSession) -> tuple[list[VlsiDomain], str]:
    domains = list(db.scalars(select(VlsiDomain).where(VlsiDomain.is_active.is_(True))))
    parents = {d.id: d for d in domains if d.parent_id is None}
    lines = [f"- {p.name}: " + ", ".join(d.name for d in domains if d.parent_id == p.id) for p in parents.values()]
    return domains, "\n".join(lines)


def _skill_lookup(db: DbSession) -> tuple[dict[str, Skill], list[str]]:
    skills = list(db.scalars(select(Skill).where(Skill.is_active.is_(True))))
    by_key = {normalise(s.name): s for s in skills}
    for alias, sid in db.execute(select(SkillAlias.alias, SkillAlias.skill_id)):
        skill = next((s for s in skills if s.id == sid), None)
        if skill:
            by_key.setdefault(alias, skill)
    return by_key, [s.name for s in skills]


def _map_domain(domains: list[VlsiDomain], domain: str | None, subdomain: str | None) -> tuple[
        uuid.UUID | None, uuid.UUID | None]:
    def find(name: str | None, top: bool) -> VlsiDomain | None:
        if not name:
            return None
        key = normalise(name)
        return next((d for d in domains if (d.parent_id is None) == top and key in (normalise(d.name), d.code)), None)
    d, s = find(domain, True), find(subdomain, False)
    if s is not None and (d is None or s.parent_id != d.id):
        d = next((x for x in domains if x.id == s.parent_id), d)
    return (d.id if d else None), (s.id if s else None)


@dataclass(frozen=True)
class MappedSkill:
    skill_id: uuid.UUID
    name: str
    category: str
    importance: str | None
    years: float | None


def parse_jd(db: DbSession, provider: AIProvider, actor: Principal, requirement_id: uuid.UUID) -> dict[str, Any]:
    req = requirements.get_visible(db, actor, requirement_id)
    if not (req.jd_text or "").strip():
        raise NotFound("This requirement has no job description text yet. Paste it or upload the JD first.")
    domains, vocab = _domain_vocab(db)
    lookup, names = _skill_lookup(db)
    doc = redact(req.jd_text, keep_compensation=True)
    outcome = ai.run_task(db, provider, task="jd.parse", document=doc, output_model=JdExtraction,
                          entity_type="requirement", entity_id=req.id, related_id=None, actor_id=actor.user_id,
                          prompt_vars={"domains": vocab},
                          hints={"skill_names": names, "domain_names": _top_names(domains)})
    out: JdExtraction = outcome.output  # type: ignore[assignment]
    mapped: list[MappedSkill] = []
    unknown: list[str] = []
    for importance, items in (("mandatory", out.mandatory_skills), ("preferred", out.preferred_skills)):
        for m in items:
            skill = lookup.get(normalise(m.name))
            if skill is None:
                unknown.append(m.name)
            elif skill.id not in {x.skill_id for x in mapped}:
                mapped.append(MappedSkill(skill.id, skill.name, skill.category, importance, m.min_years))
    domain_id, subdomain_id = _map_domain(domains, out.domain, out.subdomain)
    return {"extraction": out, "skills": mapped, "unknown_skills": sorted(set(unknown)),
            "domain_id": domain_id, "subdomain_id": subdomain_id, "record": outcome.record}


def parse_resume(db: DbSession, provider: AIProvider, actor: Principal, candidate_id: uuid.UUID) -> dict[str, Any]:
    candidate = db.get(Candidate, candidate_id)
    if candidate is None or candidate.status != "active":
        raise NotFound("Candidate not found.")
    text = db.scalar(select(CandidateResume.extracted_text).where(CandidateResume.candidate_id == candidate.id,
                                                                  CandidateResume.is_current.is_(True)))
    if not (text or "").strip():
        raise NotFound("This candidate has no readable resume. Upload a PDF, Word or text resume first.")
    domains, vocab = _domain_vocab(db)
    lookup, names = _skill_lookup(db)
    doc = redact(text, person_names=[candidate.full_name])
    outcome = ai.run_task(db, provider, task="resume.parse", document=doc, output_model=ResumeExtraction,
                          entity_type="candidate", entity_id=candidate.id, related_id=None, actor_id=actor.user_id,
                          prompt_vars={"domains": vocab},
                          hints={"skill_names": names, "domain_names": _top_names(domains)})
    out: ResumeExtraction = outcome.output  # type: ignore[assignment]
    mapped: list[MappedSkill] = []
    unknown: list[str] = []
    for m in out.skills:
        skill = lookup.get(normalise(m.name))
        if skill is None:
            unknown.append(m.name)
        elif skill.id not in {x.skill_id for x in mapped}:
            mapped.append(MappedSkill(skill.id, skill.name, skill.category, None, m.years))
    domain_id, subdomain_id = _map_domain(domains, out.domain, out.subdomain)
    return {"extraction": out, "skills": mapped, "unknown_skills": sorted(set(unknown)),
            "domain_id": domain_id, "subdomain_id": subdomain_id, "record": outcome.record}


# --- AI: explanation ----------------------------------------------------------------------------------
def explain(db: DbSession, provider: AIProvider, actor: Principal, requirement_id: uuid.UUID,
            candidate_id: uuid.UUID) -> tuple[MatchExplanation, scoring.Score, Any]:
    req = requirements.get_visible(db, actor, requirement_id)
    candidate = db.get(Candidate, candidate_id)
    if candidate is None or candidate.status != "active":
        raise NotFound("Candidate not found.")
    s, profile = score_pair(db, req, candidate)
    domains = {d.id: d.name for d in db.scalars(select(VlsiDomain))}
    cand_skills = db.execute(select(Skill.name, CandidateSkill.years).join(Skill, Skill.id == CandidateSkill.skill_id)
                             .where(CandidateSkill.candidate_id == candidate.id)).all()
    # Job-related facts only: no name, contact details, CTC or anything personal.
    facts = {
        "requirement": {"title": req.title, "experience": [str(req.exp_min), str(req.exp_max)],
                        "domain": domains.get(req.domain_id) if req.domain_id else None,
                        "subdomain": domains.get(req.subdomain_id) if req.subdomain_id else None,
                        "skills": [{"name": x.name, "mandatory": x.mandatory, "tool": x.is_tool,
                                    "min_years": str(x.min_years) if x.min_years is not None else None}
                                   for x in requirement_facts(req).skills]},
        "candidate": {"current_title": candidate.current_title, "total_years": str(candidate.total_exp_years),
                      "relevant_years": str(candidate.relevant_exp_years),
                      "domain": domains.get(candidate.domain_id) if candidate.domain_id else None,
                      "subdomain": domains.get(candidate.subdomain_id) if candidate.subdomain_id else None,
                      "skills": [{"name": n, "years": str(y) if y is not None else None} for n, y in cand_skills],
                      "notice_days": candidate.notice_days},
        "score": {"overall": s.overall, "weights_version": profile.version,
                  "components": [{"label": c.label, "weight": c.weight, "score": round(c.score, 2),
                                  "included": c.included, "detail": c.detail} for c in s.components],
                  "missing_mandatory": list(s.missing_mandatory), "short_on_years": list(s.short_on_years)},
    }
    doc = redact(json.dumps(facts, ensure_ascii=False), person_names=[candidate.full_name], drop_lines=False)
    outcome = ai.run_task(db, provider, task="match.explain", document=doc, output_model=MatchExplanation,
                          entity_type="candidate", entity_id=candidate.id, related_id=req.id, actor_id=actor.user_id)
    return outcome.output, s, outcome.record  # type: ignore[return-value]


def _top_names(domains: list[VlsiDomain]) -> list[str]:
    return [d.name for d in domains if d.parent_id is None]
