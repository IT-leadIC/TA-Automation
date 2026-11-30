"""FastAPI dependencies for authentication and authorisation.

Authorisation is enforced here, on the server, for every endpoint. The SPA hides menu items
a user cannot use, but that is convenience only.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session as DbSession

from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.errors import AppError, PermissionDenied
from app.core.middleware import client_ip
from app.modules.identity import service
from app.modules.identity.permissions import ALL_CODES
from app.modules.identity.principal import Principal


class PasswordChangeRequired(AppError):
    status_code, code, title = 403, "password_change_required", "Change your password to continue"


class MfaStepRequired(AppError):
    status_code, code, title = 401, "mfa_required", "Complete two-factor verification"


SettingsDep = Annotated[Settings, Depends(get_settings)]
DbDep = Annotated[DbSession, Depends(get_db)]


def request_ip(request: Request, settings: SettingsDep) -> str | None:
    return client_ip(request, settings.trusted_proxy_count)


IpDep = Annotated[str | None, Depends(request_ip)]


def resolve_principal(request: Request, db: DbDep, settings: SettingsDep, ip: IpDep) -> Principal:
    """Session cookie -> Principal. Tests override this one dependency."""
    return service.authenticate(db, settings, request.cookies.get(settings.session_cookie_name), ip)


def get_principal_any_stage(principal: Annotated[Principal, Depends(resolve_principal)]) -> Principal:
    """A session that has passed the password step (used by the MFA endpoints)."""
    return principal


def get_principal(principal: Annotated[Principal, Depends(resolve_principal)]) -> Principal:
    """A fully signed-in user (MFA completed where required)."""
    if principal.stage != "active":
        raise MfaStepRequired()
    return principal


def require_permission(*codes: str) -> Callable[..., Principal]:
    """Dependency factory: the caller must hold ALL of ``codes``."""
    unknown = set(codes) - ALL_CODES
    if unknown:  # fail at import time for typos, not at request time
        raise ValueError(f"unknown permission codes: {sorted(unknown)}")

    def dependency(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
        if principal.must_change_password:
            raise PasswordChangeRequired()
        if any(c not in principal.permissions for c in codes):
            raise PermissionDenied()
        return principal

    dependency.__name__ = "require_" + "_".join(c.replace(".", "_") for c in codes)
    return dependency


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
AnyStagePrincipal = Annotated[Principal, Depends(get_principal_any_stage)]
