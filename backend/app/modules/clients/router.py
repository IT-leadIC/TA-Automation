"""Clients: /api/v1/clients/*"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.modules.clients import service
from app.modules.clients.models import Client, ClientContact
from app.modules.identity.deps import DbDep, require_permission
from app.modules.identity.models import User
from app.modules.identity.principal import Principal

router = APIRouter(prefix="/clients", tags=["clients"])

CanView = Annotated[Principal, Depends(require_permission("client.view"))]
CanManage = Annotated[Principal, Depends(require_permission("client.manage"))]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ClientIn(_In):
    name: str = Field(min_length=2, max_length=200)
    industry: str | None = Field(None, max_length=120)
    website: str | None = Field(None, max_length=255)
    location: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=5000)
    account_owner_id: uuid.UUID | None = None


class ClientUpdateIn(_In):
    version: int
    name: str | None = Field(None, min_length=2, max_length=200)
    industry: str | None = Field(None, max_length=120)
    website: str | None = Field(None, max_length=255)
    location: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=5000)
    status: Literal["active", "inactive"] | None = None
    account_owner_id: uuid.UUID | None = None


class ContactIn(_In):
    name: str = Field(min_length=2, max_length=200)
    designation: str | None = Field(None, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=30, pattern=r"^[0-9+()\-\s]{6,30}$")
    is_primary: bool = False


class ContactUpdateIn(_In):
    name: str | None = Field(None, min_length=2, max_length=200)
    designation: str | None = Field(None, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=30, pattern=r"^[0-9+()\-\s]{6,30}$")
    is_primary: bool | None = None
    is_active: bool | None = None


class ContactOut(BaseModel):
    id: uuid.UUID
    name: str
    designation: str | None
    email: str | None
    phone: str | None
    is_primary: bool
    is_active: bool


class ClientSummaryOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    industry: str | None
    location: str | None
    status: str
    account_owner_name: str | None
    open_requirements: int


class ClientRequirementOut(BaseModel):
    id: uuid.UUID
    code: str
    title: str
    status: str
    priority: str
    vacancies: int
    deadline: date | None
    created_at: datetime


class ClientOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    industry: str | None
    website: str | None
    location: str | None
    status: str
    notes: str | None
    account_owner_id: uuid.UUID | None
    account_owner_name: str | None
    version: int
    created_at: datetime
    contacts: list[ContactOut]
    requirements: list[ClientRequirementOut]


def _contact_out(c: ClientContact) -> ContactOut:
    return ContactOut(id=c.id, name=c.name, designation=c.designation, email=c.email, phone=c.phone,
                      is_primary=c.is_primary, is_active=c.is_active)


def _client_out(db: DbDep, principal: Principal, c: Client) -> ClientOut:
    reqs = service.client_requirements(db, principal, c.id)
    owner = db.get(User, c.account_owner_id) if c.account_owner_id else None
    return ClientOut(
        id=c.id, code=c.code, name=c.name, industry=c.industry, website=c.website, location=c.location,
        status=c.status, notes=c.notes, account_owner_id=c.account_owner_id,
        account_owner_name=owner.full_name if owner else None, version=c.version,
        created_at=c.created_at, contacts=[_contact_out(x) for x in c.contacts],
        requirements=[ClientRequirementOut(id=r.id, code=r.code, title=r.title, status=r.status,
                                           priority=r.priority, vacancies=r.vacancies, deadline=r.deadline,
                                           created_at=r.created_at) for r in reqs],
    )


@router.get("")
def list_clients(principal: CanView, db: DbDep,
                 q: Annotated[str | None, Query(max_length=100)] = None,
                 status_filter: Annotated[Literal["active", "inactive"] | None, Query(alias="status")] = None,
                 ) -> list[ClientSummaryOut]:
    rows = service.list_clients(db, principal, q=q, status=status_filter)
    return [ClientSummaryOut(id=r.client.id, code=r.client.code, name=r.client.name, industry=r.client.industry,
                             location=r.client.location, status=r.client.status, account_owner_name=r.owner_name,
                             open_requirements=r.open_requirements) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_client(body: ClientIn, actor: CanManage, db: DbDep) -> ClientOut:
    client = service.create_client(db, actor, body.model_dump())
    return _client_out(db, actor, client)


@router.get("/{client_id}")
def get_client(client_id: uuid.UUID, principal: CanView, db: DbDep) -> ClientOut:
    return _client_out(db, principal, service.get_client(db, client_id))


@router.patch("/{client_id}")
def update_client(client_id: uuid.UUID, body: ClientUpdateIn, actor: CanManage, db: DbDep) -> ClientOut:
    changes = body.model_dump(exclude_unset=True, exclude={"version"})
    client = service.update_client(db, actor, client_id, body.version, changes)
    return _client_out(db, actor, client)


@router.post("/{client_id}/contacts", status_code=status.HTTP_201_CREATED)
def add_contact(client_id: uuid.UUID, body: ContactIn, actor: CanManage, db: DbDep) -> ContactOut:
    return _contact_out(service.add_contact(db, actor, client_id, body.model_dump()))


@router.patch("/{client_id}/contacts/{contact_id}")
def update_contact(client_id: uuid.UUID, contact_id: uuid.UUID, body: ContactUpdateIn, actor: CanManage,
                   db: DbDep) -> ContactOut:
    contact = service.update_contact(db, actor, client_id, contact_id, body.model_dump(exclude_unset=True))
    return _contact_out(contact)
