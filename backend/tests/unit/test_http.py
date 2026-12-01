"""HTTP behaviour with no database: headers, CSRF, error format, authorisation gates."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.db import get_db
from app.core.errors import NotAuthenticated
from app.core.middleware import client_ip
from app.main import create_app
from app.modules.identity.deps import resolve_principal
from app.modules.identity.permissions import DEFAULT_GRANTS, Role
from app.modules.identity.principal import Principal


class _BrokenDb:
    def execute(self, *_: object, **__: object) -> None:
        raise ConnectionError("database down")


def _principal(role: Role, *, stage: str = "active", must_change: bool = False) -> Principal:
    return Principal(user_id=uuid.uuid4(), session_id=uuid.uuid4(), email=f"{role}@leadic.example",
                     full_name="Test User", stage=stage, roles=frozenset({role.value}),
                     permissions=DEFAULT_GRANTS[role], must_change_password=must_change)


@pytest.fixture
def app():  # type: ignore[no-untyped-def]
    application = create_app()

    def no_db() -> Iterator[_BrokenDb]:
        yield _BrokenDb()

    application.dependency_overrides[get_db] = no_db
    return application


@pytest.fixture
def client(app) -> TestClient:  # type: ignore[no-untyped-def]
    return TestClient(app)


def _as(app, principal: Principal | None) -> None:  # type: ignore[no-untyped-def]
    def resolve() -> Principal:
        if principal is None:
            raise NotAuthenticated()
        return principal

    app.dependency_overrides[resolve_principal] = resolve


def _csrf(client: TestClient) -> dict[str, str]:
    client.get("/api/v1/auth/csrf")
    return {"X-CSRF-Token": client.cookies["lr_csrf"]}


def test_health_and_security_headers(client: TestClient) -> None:
    r = client.get("/healthz")
    assert r.status_code == 200
    for header in ("X-Content-Type-Options", "X-Frame-Options", "Content-Security-Policy", "X-Correlation-ID"):
        assert header in r.headers
    assert r.headers["Cache-Control"] == "no-store"


def test_readyz_reports_503_when_database_is_down(client: TestClient) -> None:
    r = client.get("/readyz")
    assert r.status_code == 503
    assert r.json() == {"status": "unavailable"}


def test_state_changing_request_without_csrf_token_is_rejected(client: TestClient) -> None:
    r = client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "x"})
    assert r.status_code == 403
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "csrf_failed"


def test_forged_csrf_token_is_rejected(client: TestClient) -> None:
    client.cookies.set("lr_csrf", "forged.token")
    r = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "forged.token"})
    assert r.status_code == 403


def test_foreign_origin_is_rejected_even_with_a_valid_token(client: TestClient) -> None:
    headers = _csrf(client) | {"Origin": "https://evil.example"}
    r = client.post("/api/v1/auth/logout", headers=headers)
    assert r.status_code == 403
    assert r.json()["detail"] == "Request origin not allowed."


def test_validation_errors_do_not_echo_submitted_values(client: TestClient) -> None:
    r = client.post("/api/v1/auth/login", headers=_csrf(client),
                    json={"email": "not-an-email-priya@", "password": "Secret!Value"})
    assert r.status_code == 422
    body = r.text
    assert "Secret!Value" not in body and "priya" not in body
    assert r.json()["correlation_id"] == r.headers["X-Correlation-ID"]


def test_anonymous_caller_gets_401(app, client: TestClient) -> None:  # type: ignore[no-untyped-def]
    _as(app, None)
    r = client.get("/api/v1/admin/users")
    assert r.status_code == 401
    assert r.json()["code"] == "not_authenticated"


def test_recruiter_cannot_open_admin_endpoints(app, client: TestClient) -> None:  # type: ignore[no-untyped-def]
    _as(app, _principal(Role.RECRUITER))
    for path in ("/api/v1/admin/users", "/api/v1/admin/audit", "/api/v1/admin/roles"):
        r = client.get(path)
        assert r.status_code == 403, path
        assert r.json()["code"] == "permission_denied"


def test_half_signed_in_session_cannot_use_the_application(app, client: TestClient) -> None:  # type: ignore[no-untyped-def]
    _as(app, _principal(Role.ADMIN, stage="mfa_pending"))
    r = client.get("/api/v1/admin/users")
    assert r.status_code == 401
    assert r.json()["code"] == "mfa_required"
    me = client.get("/api/v1/auth/me").json()
    assert me["stage"] == "mfa_pending" and me["permissions"] == []


def test_password_session_cannot_enrol_a_new_authenticator(app, client: TestClient) -> None:  # type: ignore[no-untyped-def]
    _as(app, _principal(Role.ADMIN, stage="mfa_pending"))
    r = client.post("/api/v1/auth/mfa/enrol/start", headers=_csrf(client))
    assert r.status_code == 409


def test_pending_password_change_blocks_permissioned_endpoints(app, client: TestClient) -> None:  # type: ignore[no-untyped-def]
    _as(app, _principal(Role.ADMIN, must_change=True))
    r = client.get("/api/v1/admin/users")
    assert r.status_code == 403
    assert r.json()["code"] == "password_change_required"


def test_me_returns_permissions_for_an_active_session(app, client: TestClient) -> None:  # type: ignore[no-untyped-def]
    _as(app, _principal(Role.MANAGER))
    me = client.get("/api/v1/auth/me").json()
    assert "offer.approve" in me["permissions"]
    assert "user.manage" not in me["permissions"]


class _Req:
    """Just enough of a Starlette request for client_ip()."""

    def __init__(self, peer: str | None, forwarded: str | None = None) -> None:
        self.client = type("Peer", (), {"host": peer})() if peer is not None else None
        self.headers = {"x-forwarded-for": forwarded} if forwarded is not None else {}


@pytest.mark.parametrize(
    ("peer", "forwarded", "proxies", "expected"),
    [
        ("10.0.0.5", None, 1, "10.0.0.5"),                      # direct connection
        ("172.18.0.3", "203.0.113.7", 1, "203.0.113.7"),         # via Caddy
        ("172.18.0.3", "1.2.3.4, 203.0.113.7", 1, "203.0.113.7"),  # client-forged first hop ignored
        ("172.18.0.3", "203.0.113.7", 0, "172.18.0.3"),          # header not trusted
        ("172.18.0.3", "not-an-ip", 1, None),                    # garbage header: unknown, not an error
        ("testclient", None, 1, None),                           # non-IP peer name
        ("2001:DB8::0001", None, 1, "2001:db8::1"),               # IPv6 normalised
        (None, None, 1, None),
    ],
)
def test_client_ip_only_returns_valid_addresses(peer, forwarded, proxies, expected) -> None:  # type: ignore[no-untyped-def]
    assert client_ip(_Req(peer, forwarded), proxies) == expected  # type: ignore[arg-type]


def test_api_schema_names_are_unique_and_readable() -> None:
    """Two response models with the same class name get module-qualified names in OpenAPI
    (e.g. app__modules__x__StageOut), which breaks the generated frontend types."""
    names = create_app().openapi()["components"]["schemas"].keys()
    qualified = [n for n in names if "__" in n and not n.startswith("Body_")]
    assert qualified == []
