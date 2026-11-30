"""Client use cases."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from app.core import audit
from app.core.errors import Conflict, NotFound, check_version
from app.modules.clients.models import Client, ClientContact
from app.modules.identity.models import User
from app.modules.identity.principal import Principal
from app.modules.requirements.models import JobRequirement
from app.modules.requirements.rules import WORKING
from app.modules.requirements.scoping import visible_requirements

EDITABLE_FIELDS = ("name", "industry", "website", "location", "status", "notes", "account_owner_id")


@dataclass(frozen=True, slots=True)
class ClientRow:
    client: Client
    open_requirements: int
    owner_name: str | None


def _open_counts(principal: Principal) -> Any:
    return (
        select(JobRequirement.client_id, func.count().label("n"))
        .where(JobRequirement.status.in_(WORKING), visible_requirements(principal))
        .group_by(JobRequirement.client_id)
        .subquery()
    )


def list_clients(db: DbSession, principal: Principal, *, q: str | None, status: str | None) -> list[ClientRow]:
    counts = _open_counts(principal)
    stmt = (
        select(Client, func.coalesce(counts.c.n, 0), User.full_name)
        .outerjoin(counts, counts.c.client_id == Client.id)
        .outerjoin(User, User.id == Client.account_owner_id)
        .order_by(Client.name)
    )
    if status:
        stmt = stmt.where(Client.status == status)
    if q:
        term = f"%{q.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(Client.name).like(term), func.lower(Client.code).like(term),
                              func.lower(func.coalesce(Client.industry, "")).like(term)))
    return [ClientRow(c, int(n), owner) for c, n, owner in db.execute(stmt).unique()]


def get_client(db: DbSession, client_id: uuid.UUID) -> Client:
    client = db.get(Client, client_id)
    if client is None:
        raise NotFound("Client not found.")
    return client


def _check_owner(db: DbSession, owner_id: uuid.UUID | None) -> None:
    if owner_id is not None:
        owner = db.get(User, owner_id)
        if owner is None or not owner.is_active:
            raise NotFound("The selected account owner is not an active user.")


def _name_taken(db: DbSession, name: str, exclude: uuid.UUID | None = None) -> bool:
    stmt = select(Client.id).where(func.lower(Client.name) == name.strip().lower())
    if exclude is not None:
        stmt = stmt.where(Client.id != exclude)
    return db.scalar(stmt) is not None


def create_client(db: DbSession, actor: Principal, data: dict[str, Any]) -> Client:
    if _name_taken(db, data["name"]):
        raise Conflict("A client with this name already exists.")
    _check_owner(db, data.get("account_owner_id"))
    number = db.scalar(text("SELECT nextval('client_code_seq')"))
    client = Client(code=f"CLI-{number:04d}", created_by=actor.user_id,
                    **{k: v for k, v in data.items() if k in EDITABLE_FIELDS})
    db.add(client)
    try:
        db.flush()
    except IntegrityError as exc:  # two people creating the same client at the same moment
        db.rollback()
        raise Conflict("A client with this name already exists.") from exc
    audit.record(db, "client.created", actor_id=actor.user_id, entity_type="client", entity_id=client.id,
                 after={"code": client.code, "name": client.name}, ip=actor.ip)
    db.commit()
    return client


def update_client(db: DbSession, actor: Principal, client_id: uuid.UUID, version: int,
                  changes: dict[str, Any]) -> Client:
    client = db.scalar(select(Client).where(Client.id == client_id).with_for_update())
    if client is None:
        raise NotFound("Client not found.")
    check_version(client.version, version)
    if "name" in changes and _name_taken(db, changes["name"], exclude=client.id):
        raise Conflict("A client with this name already exists.")
    if "account_owner_id" in changes:
        _check_owner(db, changes["account_owner_id"])
    changed = [k for k in EDITABLE_FIELDS if k in changes and getattr(client, k) != changes[k]]
    for key in changed:
        setattr(client, key, changes[key])
    if changed:
        client.version += 1
        audit.record(db, "client.updated", actor_id=actor.user_id, entity_type="client", entity_id=client.id,
                     after={"fields": changed, **({"status": client.status} if "status" in changed else {})},
                     ip=actor.ip)
    db.commit()
    return client


CONTACT_FIELDS = ("name", "designation", "email", "phone", "is_primary", "is_active")


def _single_primary(db: DbSession, contact: ClientContact) -> None:
    if contact.is_primary:
        for other in contact.client.contacts:
            if other.id != contact.id:
                other.is_primary = False


def add_contact(db: DbSession, actor: Principal, client_id: uuid.UUID, data: dict[str, Any]) -> ClientContact:
    client = get_client(db, client_id)
    contact = ClientContact(client_id=client.id, **{k: v for k, v in data.items() if k in CONTACT_FIELDS})
    db.add(contact)
    db.flush()
    db.refresh(client)
    _single_primary(db, contact)
    audit.record(db, "client.contact_added", actor_id=actor.user_id, entity_type="client", entity_id=client.id,
                 after={"contact_id": str(contact.id)}, ip=actor.ip)
    db.commit()
    return contact


def update_contact(db: DbSession, actor: Principal, client_id: uuid.UUID, contact_id: uuid.UUID,
                   changes: dict[str, Any]) -> ClientContact:
    contact = db.get(ClientContact, contact_id)
    if contact is None or contact.client_id != client_id:
        raise NotFound("Contact not found.")
    for key in CONTACT_FIELDS:
        if key in changes:
            setattr(contact, key, changes[key])
    _single_primary(db, contact)
    audit.record(db, "client.contact_updated", actor_id=actor.user_id, entity_type="client", entity_id=client_id,
                 after={"contact_id": str(contact.id), "fields": sorted(k for k in changes if k in CONTACT_FIELDS)},
                 ip=actor.ip)
    db.commit()
    return contact


def client_requirements(db: DbSession, principal: Principal, client_id: uuid.UUID) -> list[JobRequirement]:
    stmt = (select(JobRequirement)
            .where(JobRequirement.client_id == client_id, visible_requirements(principal))
            .order_by(JobRequirement.created_at.desc()))
    return list(db.scalars(stmt).unique())
