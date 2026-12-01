"""Every API route needs a signed-in user, except a short, reviewed list of public routes.
A new endpoint that forgets its permission check fails this test."""

from __future__ import annotations

from typing import Any

from fastapi.routing import APIRoute

from app.main import create_app
from app.modules.identity.deps import get_principal, get_principal_any_stage, resolve_principal

GUARDS = {get_principal, get_principal_any_stage, resolve_principal}
PUBLIC = {
    ("GET", "/healthz"), ("GET", "/readyz"),
    ("GET", "/auth/csrf"), ("GET", "/auth/password-policy"),
    ("POST", "/auth/login"), ("POST", "/auth/password/forgot"), ("POST", "/auth/password/reset"),
}


def _routes(routes: list[Any]) -> list[APIRoute]:
    """Every endpoint, including those inside included routers (FastAPI keeps them nested)."""
    out: list[APIRoute] = []
    for r in routes:
        if isinstance(r, APIRoute):
            out.append(r)
        elif hasattr(r, "original_router"):
            out += _routes(r.original_router.routes)
    return out


def _calls(dependant: Any) -> set[Any]:
    found = {dependant.call}
    for d in dependant.dependencies:
        found |= _calls(d)
    return found


def test_every_route_is_guarded() -> None:
    unguarded = []
    routes = _routes(create_app().routes)
    assert len(routes) > 150  # the walk really found the API
    for route in routes:
        guarded = bool(_calls(route.dependant) & GUARDS)
        for method in route.methods:
            if not guarded and (method, route.path) not in PUBLIC:
                unguarded.append(f"{method} {route.path}")
    assert unguarded == [], f"routes without a sign-in check: {unguarded}"


def test_the_public_list_is_still_accurate() -> None:
    paths = {(m, r.path) for r in _routes(create_app().routes) for m in r.methods}
    stale = {p for p in PUBLIC if p not in paths}
    assert stale == set(), f"remove these from PUBLIC: {stale}"
