"""Reference data: /api/v1/taxonomy/*"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.modules.identity.deps import CurrentPrincipal, DbDep, require_permission
from app.modules.identity.principal import Principal
from app.modules.taxonomy import service
from app.modules.taxonomy.models import Skill, VlsiDomain

router = APIRouter(prefix="/taxonomy", tags=["taxonomy"])

Category = Literal["skill", "tool", "language", "methodology", "protocol"]


class SubdomainOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str


class DomainOut(SubdomainOut):
    subdomains: list[SubdomainOut]


class SkillOut(BaseModel):
    id: uuid.UUID
    name: str
    category: str
    vendor: str | None
    aliases: list[str]


class SkillIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    category: Category
    vendor: str | None = Field(None, max_length=60)
    aliases: list[str] = Field(default_factory=list, max_length=20)


def skill_out(s: Skill) -> SkillOut:
    return SkillOut(id=s.id, name=s.name, category=s.category, vendor=s.vendor,
                    aliases=sorted(a.alias for a in s.aliases))


@router.get("/domains")
def domains(_: CurrentPrincipal, db: DbDep) -> list[DomainOut]:
    rows = list(db.scalars(select(VlsiDomain).where(VlsiDomain.is_active.is_(True))
                           .order_by(VlsiDomain.sort_order, VlsiDomain.name)))
    children: dict[uuid.UUID, list[SubdomainOut]] = {}
    for d in rows:
        if d.parent_id:
            children.setdefault(d.parent_id, []).append(SubdomainOut(id=d.id, code=d.code, name=d.name))
    return [DomainOut(id=d.id, code=d.code, name=d.name, subdomains=children.get(d.id, []))
            for d in rows if d.parent_id is None]


@router.get("/skills")
def skills(_: CurrentPrincipal, db: DbDep,
           q: Annotated[str | None, Query(max_length=100)] = None,
           category: Category | None = None,
           limit: Annotated[int, Query(ge=1, le=500)] = 50) -> list[SkillOut]:
    return [skill_out(s) for s in service.search_skills(db, q, category, limit)]


@router.post("/skills", status_code=status.HTTP_201_CREATED)
def create_skill(body: SkillIn, actor: Annotated[Principal, Depends(require_permission("requirement.manage"))],
                 db: DbDep) -> SkillOut:
    return skill_out(service.create_skill(db, name=body.name, category=body.category, vendor=body.vendor,
                                          aliases=body.aliases, actor_id=actor.user_id, ip=actor.ip))
