"""Notifications: my notices and choices; the administrator's settings."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.modules.identity.deps import CurrentPrincipal, DbDep, require_permission
from app.modules.identity.principal import Principal
from app.modules.notifications import service
from app.modules.notifications.catalog import TYPES

router = APIRouter(tags=["notifications"])
CanSettings = Annotated[Principal, Depends(require_permission("settings.manage"))]


class NotificationOut(BaseModel):
    id: uuid.UUID
    type: str
    title: str
    body: str | None
    link: str | None
    read_at: datetime | None
    created_at: datetime


class NotificationList(BaseModel):
    items: list[NotificationOut]
    unread: int


class UnreadOut(BaseModel):
    unread: int


@router.get("/notifications", response_model=NotificationList)
def list_mine(actor: CurrentPrincipal, db: DbDep, unread_only: bool = False,
              limit: Annotated[int, Query(ge=1, le=200)] = 50) -> NotificationList:
    rows = service.mine(db, actor.user_id, unread_only=unread_only, limit=limit)
    return NotificationList(items=[NotificationOut.model_validate(r, from_attributes=True) for r in rows],
                            unread=service.unread_count(db, actor.user_id))


@router.get("/notifications/unread", response_model=UnreadOut)
def unread(actor: CurrentPrincipal, db: DbDep) -> UnreadOut:
    return UnreadOut(unread=service.unread_count(db, actor.user_id))


@router.post("/notifications/{notification_id}/read", response_model=NotificationOut)
def read(notification_id: uuid.UUID, actor: CurrentPrincipal, db: DbDep) -> NotificationOut:
    return NotificationOut.model_validate(service.mark_read(db, actor.user_id, notification_id), from_attributes=True)


@router.post("/notifications/read-all", response_model=UnreadOut)
def read_all(actor: CurrentPrincipal, db: DbDep) -> UnreadOut:
    service.mark_all_read(db, actor.user_id)
    return UnreadOut(unread=0)


# --- my choices -------------------------------------------------------------------------------
class ChoiceOut(BaseModel):
    code: str
    label: str
    description: str
    enabled: bool
    email_allowed: bool
    in_app: bool
    email: bool


class ChoiceIn(BaseModel):
    code: str = Field(max_length=40)
    in_app: bool
    email: bool


def _choices(rows: list[service.Choice]) -> list[ChoiceOut]:
    return [ChoiceOut.model_validate(c, from_attributes=True) for c in rows]


@router.get("/notifications/preferences", response_model=list[ChoiceOut])
def get_preferences(actor: CurrentPrincipal, db: DbDep) -> list[ChoiceOut]:
    return _choices(service.preferences(db, actor.user_id))


@router.put("/notifications/preferences", response_model=list[ChoiceOut])
def put_preferences(body: list[ChoiceIn], actor: CurrentPrincipal, db: DbDep) -> list[ChoiceOut]:
    return _choices(service.save_preferences(db, actor.user_id, {c.code: (c.in_app, c.email) for c in body}))


# --- administrator ----------------------------------------------------------------------------
class TypeInfo(BaseModel):
    code: str
    label: str
    description: str


class NotificationAdminOut(BaseModel):
    settings: service.NotificationSettings
    types: list[TypeInfo]


def _admin(s: service.NotificationSettings) -> NotificationAdminOut:
    return NotificationAdminOut(settings=s, types=[TypeInfo(code=t.code, label=t.label, description=t.description)
                                                   for t in TYPES])


@router.get("/admin/notifications", response_model=NotificationAdminOut)
def get_settings(_: CanSettings, db: DbDep) -> NotificationAdminOut:
    return _admin(service.load_settings(db))


@router.put("/admin/notifications", response_model=NotificationAdminOut)
def put_settings(body: service.NotificationSettings, actor: CanSettings, db: DbDep) -> NotificationAdminOut:
    return _admin(service.save_settings(db, actor, body))
