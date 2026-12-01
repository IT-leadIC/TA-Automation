"""Sourcing: connector settings, sourcing runs, import batches and rows.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

TSTZ = sa.DateTime(timezone=True)
MODES = "('disabled', 'assisted', 'mock', 'live')"


def upgrade() -> None:
    t = "integration_configurations"
    op.create_table(
        t,
        sa.Column("key", sa.String(30), nullable=False),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(f"mode IN {MODES}", name=op.f("ck_integration_configurations_mode_valid")),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], name=op.f("fk_integration_configurations_updated_by_users"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_integration_configurations")),
    )

    t = "sourcing_runs"
    op.create_table(
        t,
        sa.Column("requirement_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("filters", pg.JSONB(), nullable=False),
        sa.Column("results_found", sa.Integer(), nullable=True),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(f"mode IN {MODES}", name=op.f("ck_sourcing_runs_mode_valid")),
        sa.ForeignKeyConstraint(["requirement_id"], ["job_requirements.id"],
                                name=op.f("fk_sourcing_runs_requirement_id_job_requirements"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_sourcing_runs_created_by_users"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sourcing_runs")),
    )
    op.create_index(op.f("ix_sourcing_runs_requirement_id"), t, ["requirement_id"])

    t = "import_batches"
    op.create_table(
        t,
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("file_name", sa.String(200), nullable=True),
        sa.Column("requirement_id", sa.Uuid(), nullable=True),
        sa.Column("sourcing_run_id", sa.Uuid(), nullable=True),
        sa.Column("add_to_pipeline", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("headers", pg.JSONB(), nullable=False),
        sa.Column("mapping", pg.JSONB(), nullable=False),
        sa.Column("rows_total", sa.Integer(), server_default="0", nullable=False),
        sa.Column("entitlement_confirmed_at", TSTZ, nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", TSTZ, nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("kind IN ('spreadsheet', 'resumes', 'connector')", name=op.f("ck_import_batches_kind_valid")),
        sa.CheckConstraint("status IN ('pending', 'processing', 'done', 'cancelled')",
                           name=op.f("ck_import_batches_status_valid")),
        sa.ForeignKeyConstraint(["requirement_id"], ["job_requirements.id"],
                                name=op.f("fk_import_batches_requirement_id_job_requirements"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sourcing_run_id"], ["sourcing_runs.id"],
                                name=op.f("fk_import_batches_sourcing_run_id_sourcing_runs"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_import_batches_created_by_users"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_batches")),
    )
    op.create_index("ix_import_batches_created_by", t, ["created_by", "created_at"])
    op.create_index(op.f("ix_import_batches_requirement_id"), t, ["requirement_id"])

    t = "import_rows"
    op.create_table(
        t,
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("data", pg.JSONB(), nullable=True),
        sa.Column("file_id", sa.Uuid(), nullable=True),
        sa.Column("outcome", sa.String(20), nullable=True),
        sa.Column("message", sa.String(300), nullable=True),
        sa.Column("candidate_id", sa.Uuid(), nullable=True),
        sa.Column("added_to_pipeline", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("processed_at", TSTZ, nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("outcome IS NULL OR outcome IN ('created', 'attached', 'flagged', 'rejected', 'skipped')",
                           name=op.f("ck_import_rows_outcome_valid")),
        sa.ForeignKeyConstraint(["batch_id"], ["import_batches.id"], name=op.f("fk_import_rows_batch_id_import_batches"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["file_id"], ["stored_files.id"], name=op.f("fk_import_rows_file_id_stored_files"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["candidate_id"], ["candidates.id"], name=op.f("fk_import_rows_candidate_id_candidates"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_rows")),
    )
    op.create_index("ix_import_rows_batch", t, ["batch_id", "row_number"])

    op.add_column("candidate_sources", sa.Column("import_batch_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(op.f("fk_candidate_sources_import_batch_id_import_batches"), "candidate_sources",
                          "import_batches", ["import_batch_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint(op.f("fk_candidate_sources_import_batch_id_import_batches"), "candidate_sources",
                       type_="foreignkey")
    op.drop_column("candidate_sources", "import_batch_id")
    op.drop_table("import_rows")
    op.drop_table("import_batches")
    op.drop_table("sourcing_runs")
    op.drop_table("integration_configurations")
