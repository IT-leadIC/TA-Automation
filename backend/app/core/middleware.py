"""HTTP middleware: correlation IDs + access log, security headers, CSRF protection."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from app.core.config import Settings
from app.core.errors import problem
from app.core.logging import correlation_id_var

log = logging.getLogger("app.access")

CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_CORRELATION_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    # API responses are JSON; the SPA's CSP is set by Caddy for static files.
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cache-Control": "no-store",
}

Handler = Callable[[Request], Awaitable[Response]]


# --- CSRF (signed double-submit cookie) ------------------------------------------------
def new_csrf_token(secret_key: str) -> str:
    nonce = secrets.token_urlsafe(24)
    sig = hmac.new(secret_key.encode(), nonce.encode(), hashlib.sha256).hexdigest()
    return f"{nonce}.{sig}"


def csrf_token_valid(token: str, secret_key: str) -> bool:
    nonce, _, sig = token.partition(".")
    if not nonce or not sig:
        return False
    expected = hmac.new(secret_key.encode(), nonce.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def set_csrf_cookie(response: Response, settings: Settings) -> str:
    token = new_csrf_token(settings.secret_key)
    # Readable by the SPA (not HttpOnly) so it can echo it in the header: that is the point.
    response.set_cookie(
        settings.csrf_cookie_name, token, secure=settings.cookie_secure, httponly=False,
        samesite="lax", path="/",
    )
    return token


def _valid_ip(value: str | None) -> str | None:
    """Normalised IP address, or None. The value is stored in PostgreSQL ``inet`` columns and
    used as a rate-limit key, so anything that is not an IP (a garbled or forged header, a
    unix-socket peer name) is recorded as unknown rather than breaking the request."""
    if not value:
        return None
    try:
        return str(ipaddress.ip_address(value.strip().strip("[]")))
    except ValueError:
        return None


def client_ip(request: Request, trusted_proxy_count: int) -> str | None:
    """Client address, trusting only the last N hops of X-Forwarded-For (our own proxies)."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and trusted_proxy_count > 0:
        hops = [h.strip() for h in forwarded.split(",") if h.strip()]
        if len(hops) >= trusted_proxy_count:
            return _valid_ip(hops[-trusted_proxy_count])
    return _valid_ip(request.client.host if request.client else None)


def install_middleware(app: FastAPI, settings: Settings) -> None:
    @app.middleware("http")
    async def csrf_guard(request: Request, call_next: Handler) -> Response:
        if request.method not in SAFE_METHODS and request.url.path.startswith("/api/"):
            # Browsers always send Origin on cross-site POSTs; reject any foreign origin.
            origin = request.headers.get("origin")
            if origin and origin.lower() != settings.public_origin:
                return problem(403, "csrf_failed", "Security check failed", "Request origin not allowed.")
            cookie = request.cookies.get(settings.csrf_cookie_name, "")
            header = request.headers.get(CSRF_HEADER, "")
            if not (
                cookie
                and header
                and hmac.compare_digest(cookie, header)
                and csrf_token_valid(header, settings.secret_key)
            ):
                return problem(403, "csrf_failed", "Security token missing or expired. Reload the page.")
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Handler) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if settings.cookie_secure:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response

    # Registered last = outermost: every response (including CSRF rejections) gets an ID.
    @app.middleware("http")
    async def correlation_and_access_log(request: Request, call_next: Handler) -> Response:
        incoming = request.headers.get("x-correlation-id", "")
        cid = incoming if _CORRELATION_RE.match(incoming) else secrets.token_hex(8)
        token = correlation_id_var.set(cid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers["X-Correlation-ID"] = cid
            # Path only: query strings can carry personal data.
            log.info(
                "%s %s %s %.1fms", request.method, request.url.path, response.status_code,
                (time.perf_counter() - start) * 1000,
            )
            return response
        finally:
            correlation_id_var.reset(token)
