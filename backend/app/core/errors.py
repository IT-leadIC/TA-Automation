"""RFC 9457 problem+json errors with a correlation ID.

Responses never contain stack traces, SQL or personal data. Unexpected errors are logged
server-side with the correlation ID, so support can find them from what the user sees.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import correlation_id_var

log = logging.getLogger(__name__)

PROBLEM_JSON = "application/problem+json"


class AppError(Exception):
    """A business error safe to show to the user."""

    status_code = 400
    code = "bad_request"
    title = "Request could not be completed"

    def __init__(self, detail: str | None = None, *, extra: dict[str, Any] | None = None) -> None:
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        self.extra = extra or {}


class NotAuthenticated(AppError):
    status_code, code, title = 401, "not_authenticated", "Sign-in required"


class PermissionDenied(AppError):
    status_code, code, title = 403, "permission_denied", "You do not have permission for this action"


class NotFound(AppError):
    status_code, code, title = 404, "not_found", "Not found"


class Conflict(AppError):
    status_code, code, title = 409, "conflict", "Conflict"


class EditConflict(AppError):
    """Optimistic locking: the record changed since the caller loaded it."""

    status_code, code = 409, "edit_conflict"
    title = "Someone else changed this record while you were editing. Reload to see their changes."


def check_version(current: int, expected: int) -> None:
    if current != expected:
        raise EditConflict(extra={"current_version": current})


class Unprocessable(AppError):
    """Well-formed request that breaks a business rule; ``problems`` lists what to fix."""

    status_code, code, title = 422, "rule_violation", "This cannot be done yet"


class TooManyRequests(AppError):
    status_code, code, title = 429, "too_many_requests", "Too many attempts"


def problem(status: int, code: str, title: str, detail: str | None = None, **extra: Any) -> JSONResponse:
    body: dict[str, Any] = {
        "type": f"https://errors.leadic-recruit/{code}",
        "title": title,
        "status": status,
        "code": code,
        "correlation_id": correlation_id_var.get(),
    }
    if detail:
        body["detail"] = detail
    body.update(extra)
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return problem(exc.status_code, exc.code, exc.title, exc.detail, **exc.extra)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Report field locations and messages only; never echo submitted values (may be PII).
        errors = [
            {"loc": [str(p) for p in e.get("loc", ())], "msg": e.get("msg", ""), "type": e.get("type", "")}
            for e in exc.errors()
        ]
        return problem(422, "validation_error", "Some fields are invalid", errors=errors)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else None
        return problem(exc.status_code, f"http_{exc.status_code}", detail or "Request failed")

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error", exc_info=exc)
        return problem(500, "internal_error", "Something went wrong. Quote the correlation ID to support.")
