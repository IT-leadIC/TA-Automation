"""FastAPI application factory."""

from __future__ import annotations

import logging

from fastapi import APIRouter, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import install_middleware
from app.modules.clients.router import router as clients_router
from app.modules.comms.router import router as comms_router
from app.modules.dedupe.router import router as duplicates_router
from app.modules.governance.router import router as governance_router
from app.modules.hiring.router import router as hiring_router
from app.modules.identity.admin_router import router as admin_router
from app.modules.identity.deps import DbDep
from app.modules.identity.router import router as auth_router
from app.modules.matching.router import router as matching_router
from app.modules.notifications.router import router as notifications_router
from app.modules.pipeline.router import router as pipeline_router
from app.modules.reports.router import router as reports_router
from app.modules.requirements.router import router as requirements_router
from app.modules.sourcing.router import router as sourcing_router
from app.modules.talent.router import router as candidates_router
from app.modules.taxonomy.router import router as taxonomy_router

API_PREFIX = "/api/v1"

log = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="LeadIC Recruit API",
        version="0.1.0",
        # API docs are for developers/admins; hidden in production (docs/01 section 13).
        docs_url=None if settings.is_production else f"{API_PREFIX}/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else f"{API_PREFIX}/openapi.json",
    )
    install_error_handlers(app)
    install_middleware(app, settings)

    api = APIRouter(prefix=API_PREFIX)
    api.include_router(auth_router)
    api.include_router(admin_router)
    api.include_router(taxonomy_router)
    api.include_router(clients_router)
    api.include_router(requirements_router)
    api.include_router(candidates_router)
    api.include_router(pipeline_router)
    api.include_router(duplicates_router)
    api.include_router(matching_router)
    api.include_router(sourcing_router)
    api.include_router(comms_router)
    api.include_router(hiring_router)
    api.include_router(notifications_router)
    api.include_router(reports_router)
    api.include_router(governance_router)
    app.include_router(api)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        """Liveness: the process is up."""
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False, response_model=None)
    def readyz(db: DbDep) -> dict[str, str] | JSONResponse:
        """Readiness: the database answers. 503 (not 500) so orchestrators retry quietly."""
        try:
            db.execute(text("SELECT 1"))
        except Exception:
            log.warning("readiness check failed: database unreachable")
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ready"}

    return app
