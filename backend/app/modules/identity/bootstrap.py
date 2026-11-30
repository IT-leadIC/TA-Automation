"""Sync the permission catalogue and system roles into the database (idempotent).

Rule for evolving defaults without overwriting admin customisations: when a permission code
appears in the database for the FIRST time, it is granted to every system role whose default
grants include it. Existing grants are never removed or re-added by this sync.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.modules.identity.models import Permission, Role
from app.modules.identity.permissions import CATALOGUE, DEFAULT_GRANTS, ROLE_NAMES


def sync_permissions_and_roles(db: DbSession) -> dict[str, int]:
    existing = {p.code: p for p in db.scalars(select(Permission))}
    roles = {r.code: r for r in db.scalars(select(Role))}

    new_roles = 0
    for role_code, name in ROLE_NAMES.items():
        if role_code.value not in roles:
            role = Role(code=role_code.value, name=name, is_system=True)
            db.add(role)
            roles[role_code.value] = role
            new_roles += 1

    new_codes = 0
    for pdef in CATALOGUE:
        perm = existing.get(pdef.code)
        if perm is None:
            perm = Permission(code=pdef.code, description=pdef.description)
            db.add(perm)
            new_codes += 1
            for role_code, grants in DEFAULT_GRANTS.items():
                if pdef.code in grants:
                    roles[role_code.value].permissions.append(perm)
        elif perm.description != pdef.description:
            perm.description = pdef.description

    db.commit()
    return {"roles_created": new_roles, "permissions_created": new_codes}
