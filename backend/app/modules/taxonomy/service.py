"""Reference-data use cases: idempotent seed, lookups, adding skills."""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.errors import Conflict, NotFound
from app.modules.taxonomy.models import Skill, SkillAlias, VlsiDomain
from app.modules.taxonomy.seed_data import DOMAINS, SKILLS


def normalise(text: str) -> str:
    return " ".join(text.strip().lower().split())


def sync_reference_data(db: DbSession) -> dict[str, int]:
    """Add missing seed entries. Never removes or renames existing ones."""
    added = {"domains": 0, "skills": 0, "aliases": 0}
    existing_domains = {d.code: d for d in db.scalars(select(VlsiDomain))}
    for order, (code, name, subs) in enumerate(DOMAINS):
        parent = existing_domains.get(code)
        if parent is None:
            parent = VlsiDomain(code=code, name=name, sort_order=order)
            db.add(parent)
            db.flush()
            existing_domains[code] = parent
            added["domains"] += 1
        for sub_order, (sub_code, sub_name) in enumerate(subs):
            if sub_code not in existing_domains:
                child = VlsiDomain(code=sub_code, name=sub_name, parent_id=parent.id, sort_order=sub_order)
                db.add(child)
                existing_domains[sub_code] = child
                added["domains"] += 1

    by_name = {normalise(s.name): s for s in db.scalars(select(Skill))}
    taken_aliases = set(db.scalars(select(SkillAlias.alias)))
    for name, category, vendor, aliases in SKILLS:
        skill = by_name.get(normalise(name))
        if skill is None:
            skill = Skill(name=name, category=category, vendor=vendor)
            db.add(skill)
            db.flush()
            by_name[normalise(name)] = skill
            added["skills"] += 1
        for alias in aliases:
            a = normalise(alias)
            if a not in taken_aliases and a not in by_name:
                db.add(SkillAlias(alias=a, skill_id=skill.id))
                taken_aliases.add(a)
                added["aliases"] += 1
    db.commit()
    return added


def search_skills(db: DbSession, q: str | None, category: str | None, limit: int) -> list[Skill]:
    stmt = select(Skill).where(Skill.is_active.is_(True))
    if category:
        stmt = stmt.where(Skill.category == category)
    if q:
        term = f"%{normalise(q)}%"
        alias_match = select(SkillAlias.skill_id).where(SkillAlias.alias.like(term))
        stmt = stmt.where(or_(func.lower(Skill.name).like(term), Skill.id.in_(alias_match)))
    return list(db.scalars(stmt.order_by(Skill.name).limit(limit)))


def create_skill(db: DbSession, *, name: str, category: str, vendor: str | None, aliases: list[str],
                 actor_id: uuid.UUID, ip: str | None) -> Skill:
    key = normalise(name)
    clash = db.scalar(select(Skill).where(func.lower(Skill.name) == key))
    if clash is None:
        alias_owner = db.scalar(select(SkillAlias.skill_id).where(SkillAlias.alias == key))
        clash = db.get(Skill, alias_owner) if alias_owner else None
    if clash is not None:
        raise Conflict(f"'{name}' already exists as '{clash.name}'.", extra={"existing_id": str(clash.id)})
    skill = Skill(name=" ".join(name.split()), category=category, vendor=vendor or None, created_by=actor_id)
    db.add(skill)
    db.flush()
    for alias in {normalise(a) for a in aliases if a.strip()} - {key}:
        if db.get(SkillAlias, alias) is not None:
            raise Conflict(f"The alias '{alias}' is already used by another skill.")
        db.add(SkillAlias(alias=alias, skill_id=skill.id))
    audit.record(db, "taxonomy.skill_created", actor_id=actor_id, entity_type="skill", entity_id=skill.id,
                 after={"name": skill.name, "category": category}, ip=ip)
    db.commit()
    db.refresh(skill)
    return skill


def get_domain(db: DbSession, domain_id: uuid.UUID) -> VlsiDomain:
    domain = db.get(VlsiDomain, domain_id)
    if domain is None or not domain.is_active:
        raise NotFound("Domain not found.")
    return domain
