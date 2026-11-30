"""User, role and audit administration: /api/v1/admin/*"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select

from app.core.mailer import MailerDep
from app.modules.identity import service
from app.modules.identity.deps import DbDep, SettingsDep, require_permission
from app.modules.identity.models import AuditLog, Permission, Role, User
from app.modules.identity.principal import Principal
from app.modules.identity.schemas import (
    AuditOut,
    AuditPageOut,
    PermissionOut,
    RoleOut,
    SessionOut,
    UserCreateIn,
    UserOut,
    UserUpdateIn,
)

router = APIRouter(prefix="/admin", tags=["admin"])

CanViewUsers = Annotated[Principal, Depends(require_permission("user.view"))]
CanManageUsers = Annotated[Principal, Depends(require_permission("user.manage"))]
CanManageSessions = Annotated[Principal, Depends(require_permission("session.manage"))]
CanViewAudit = Annotated[Principal, Depends(require_permission("audit.view"))]


def _user_out(u: User) -> UserOut:
    return UserOut(id=u.id, email=u.email, full_name=u.full_name, is_active=u.is_active,
                   roles=sorted(u.role_codes), mfa_enabled=u.mfa_enabled,
                   invited_pending=u.password_hash is None, last_login_at=u.last_login_at,
                   created_at=u.created_at)


@router.get("/users")
def list_users(_: CanViewUsers, db: DbDep) -> list[UserOut]:
    return [_user_out(u) for u in db.scalars(select(User).order_by(User.full_name))]


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreateIn, actor: CanManageUsers, db: DbDep, settings: SettingsDep,
                mailer: MailerDep) -> UserOut:
    user = service.create_user(db, settings, mailer, actor, email=body.email, full_name=body.full_name,
                               role_codes=[r.value for r in body.roles])
    return _user_out(user)


@router.patch("/users/{user_id}")
def update_user(user_id: uuid.UUID, body: UserUpdateIn, actor: CanManageUsers, db: DbDep) -> UserOut:
    user = service.update_user(db, actor, user_id, full_name=body.full_name,
                               role_codes=[r.value for r in body.roles] if body.roles is not None else None,
                               is_active=body.is_active)
    return _user_out(user)


@router.post("/users/{user_id}/mfa-reset", status_code=status.HTTP_204_NO_CONTENT)
def reset_mfa(user_id: uuid.UUID, actor: CanManageUsers, db: DbDep) -> None:
    service.reset_user_mfa(db, actor, user_id)


@router.post("/users/{user_id}/resend-invite", status_code=status.HTTP_204_NO_CONTENT)
def resend_invite(user_id: uuid.UUID, actor: CanManageUsers, db: DbDep, settings: SettingsDep,
                  mailer: MailerDep) -> None:
    service.resend_invite(db, settings, mailer, actor, user_id)


@router.get("/users/{user_id}/sessions")
def user_sessions(user_id: uuid.UUID, _: CanManageSessions, db: DbDep) -> list[SessionOut]:
    return [SessionOut(id=s.id, created_at=s.created_at, last_seen_at=s.last_seen_at,
                       ip=str(s.ip) if s.ip else None, user_agent=s.user_agent)
            for s in service.list_active_sessions(db, user_id)]


@router.post("/users/{user_id}/sessions/revoke", status_code=status.HTTP_204_NO_CONTENT)
def revoke_sessions(user_id: uuid.UUID, actor: CanManageSessions, db: DbDep) -> None:
    service.revoke_user_sessions(db, actor, user_id)


@router.get("/roles")
def list_roles(_: CanViewUsers, db: DbDep) -> list[RoleOut]:
    return [RoleOut(code=r.code, name=r.name, is_system=r.is_system,
                    permissions=sorted(p.code for p in r.permissions))
            for r in db.scalars(select(Role).order_by(Role.name))]


@router.get("/permissions")
def list_permissions(_: CanViewUsers, db: DbDep) -> list[PermissionOut]:
    return [PermissionOut(code=p.code, description=p.description)
            for p in db.scalars(select(Permission).order_by(Permission.code))]


@router.get("/audit")
def audit_log(_: CanViewAudit, db: DbDep,
              before: Annotated[uuid.UUID | None, Query(description="cursor: id of the last item seen")] = None,
              action: Annotated[str | None, Query(max_length=80)] = None,
              entity_id: uuid.UUID | None = None,
              limit: Annotated[int, Query(ge=1, le=200)] = 50) -> AuditPageOut:
    # UUIDv7 ids are time-ordered, so the id doubles as a stable pagination cursor.
    stmt = (select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.actor_id)
            .order_by(AuditLog.id.desc()).limit(limit + 1))
    if before is not None:
        stmt = stmt.where(AuditLog.id < before)
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action, autoescape=True))
    if entity_id is not None:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    rows = db.execute(stmt).all()
    items = [AuditOut(id=a.id, at=a.at, actor_id=a.actor_id, actor_email=email, action=a.action,
                      entity_type=a.entity_type, entity_id=a.entity_id, before=a.before, after=a.after,
                      ip=str(a.ip) if a.ip else None, correlation_id=a.correlation_id)
             for a, email in rows[:limit]]
    return AuditPageOut(items=items, next_cursor=items[-1].id if len(rows) > limit else None)
