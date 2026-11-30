"""Migration checks that need no database: the SQL renders, and every model table and
column appears in it (a fast drift guard; the integration suite does a full comparison)."""

from __future__ import annotations

import io
import re
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.models import Base

BACKEND = Path(__file__).resolve().parents[2]


def _offline_sql() -> str:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.attributes["database_url"] = "postgresql+psycopg://user:pass@localhost/offline"
    buf = io.StringIO()
    cfg.output_buffer = buf
    command.upgrade(cfg, "head", sql=True)
    return buf.getvalue()


def test_migrations_render_and_cover_every_model_column() -> None:
    sql = _offline_sql()
    for table in Base.metadata.sorted_tables:
        match = re.search(rf"CREATE TABLE {table.name} \((.*?)\n\);", sql, re.S)
        assert match, f"table {table.name} missing from migrations"
        block = match.group(1)
        for column in table.columns:
            assert re.search(rf"^\s*{column.name} ", block, re.M), f"{table.name}.{column.name} missing"


def test_audit_log_is_append_only_in_the_database() -> None:
    sql = _offline_sql()
    assert "BEFORE UPDATE OR DELETE ON audit_logs" in sql
