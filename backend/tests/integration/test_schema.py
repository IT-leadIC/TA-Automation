"""The migrated database matches the SQLAlchemy models exactly (no drift)."""

from __future__ import annotations

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session as DbSession

from app.models import Base
from app.workers.housekeeping import purge_expired_auth_records

pytestmark = pytest.mark.integration


def test_migrations_match_models(engine: Engine) -> None:
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        diff = [
            d for d in compare_metadata(ctx, Base.metadata)
            if not (d[0] == "remove_table" and d[1].name == "alembic_version")
        ]
    assert diff == [], diff


def test_housekeeping_purge_is_idempotent(db: DbSession) -> None:
    assert purge_expired_auth_records(db) == {"sessions": 0, "tokens": 0}
    assert purge_expired_auth_records(db) == {"sessions": 0, "tokens": 0}
