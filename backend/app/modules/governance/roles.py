"""Custom roles and permission grants (role.manage).

The Administrator role always holds every permission and cannot be edited, so the system can never
be locked out. Other roles, including Manager and Recruiter, can be adjusted; changes apply on the
next request of every member, because permissions are read for each request.
"""

from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.errors import Conflict, NotFound, Unprocessable
from app.modules.identity.models import Permission, Role, user_roles
from app.modules.identity.permissions import ALL_CODES
from app.modules.identity.permissions import Role as RoleCode
from app.modules.identity.principal import Principal

CODE = re.compile(r"^[a-z][a-z0-9_]{2,29}$")


def _perms(db: DbSession, codes: list[str]) -> list[Permission]:
    unknown = set(codes) - ALL_CODES
    if unknown:
        raise Unprocessable(f"Unknown permissions: {', '.join(sorted(unknown))}.")
    return list(db.scalars(select(Permission).where(Permission.code.in_(codes))))


def members(db: DbSession, role: Role) -> int:
    return int(db.scalar(select(func.count()).select_from(user_roles).where(user_roles.c.role_id == role.id)) or 0)


def create(db: DbSession, actor: Principal, *, code: str, name: str, permissions: list[str]) -> Role:
    if not CODE.match(code):
        raise Unprocessable("Use 3 to 30 lower-case letters, digits or underscores for the code, "
                            "starting with a letter.")
    if db.scalar(select(Role.id).where(Role.code == code)):
        raise Conflict("A role with this code already exists.")
    role = Role(code=code, name=name.strip(), is_system=False, permissions=_perms(db, permissions))
    db.add(role)
    db.flush()
    audit.record(db, "role.created", actor_id=actor.user_id, entity_type="role", entity_id=role.id,
                 after={"role": code, "permissions": sorted(permissions)}, ip=actor.ip)
    db.commit()
    return role


def _get(db: DbSession, code: str) -> Role:
    role = db.scalar(select(Role).where(Role.code == code))
    if role is None:
        raise NotFound("Role not found.")
    return role


def update(db: DbSession, actor: Principal, code: str, *, name: str | None, permissions: list[str] | None) -> Role:
    role = _get(db, code)
    if role.code == RoleCode.ADMIN:
        raise Conflict("The Administrator role always has every permission and cannot be changed.")
    before = sorted(p.code for p in role.permissions)
    if name is not None:
        role.name = name.strip()
    if permissions is not None:
        role.permissions = _perms(db, permissions)
    audit.record(db, "role.updated", actor_id=actor.user_id, entity_type="role", entity_id=role.id,
                 before={"permissions": before}, after={"permissions": sorted(p.code for p in role.permissions)},
                 ip=actor.ip)
    db.commit()
    return role


def delete(db: DbSession, actor: Principal, code: str) -> None:
    role = _get(db, code)
    if role.is_system:
        raise Conflict("Built-in roles cannot be deleted.")
    if members(db, role):
        raise Conflict("Move the people in this role to another role first.")
    audit.record(db, "role.deleted", actor_id=actor.user_id, entity_type="role", entity_id=role.id,
                 after={"role": role.code}, ip=actor.ip)
    db.delete(role)
    db.commit()
