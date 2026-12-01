"""Migration checks that need no database: the SQL renders, and every model table and
column appears in it (a fast drift guard; the integration suite does a full comparison)."""

from __future__ import annotations

import io
import re
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.dialects import postgresql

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
            line = (re.search(rf"^\s*{column.name} (.*)$", block, re.M)
                    or re.search(rf"ALTER TABLE {table.name} ADD COLUMN {column.name} (.*);", sql))  # later migration
            assert line, f"{table.name}.{column.name} missing"
            expected_type = column.type.compile(dialect=postgresql.dialect())
            assert line.group(1).startswith(expected_type), (
                f"{table.name}.{column.name}: migration has '{line.group(1)}', model expects {expected_type}")
            null_sql = "NOT NULL" in line.group(1)
            assert null_sql == (not column.nullable), f"{table.name}.{column.name}: nullability differs"
        for index in table.indexes:
            assert re.search(rf"CREATE (UNIQUE )?INDEX {index.name} ON {table.name} ", sql), (
                f"index {index.name} on {table.name} missing from migrations")


def test_audit_log_is_append_only_in_the_database() -> None:
    sql = _offline_sql()
    assert "BEFORE UPDATE OR DELETE ON audit_logs" in sql
