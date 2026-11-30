"""Reference data, clients, stored files, job requirements and assignments.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TSTZ = sa.DateTime(timezone=True)


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TSTZ, server_default=sa.func.now(), nullable=False),
    ]


def _user_fk(table: str, column: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([column], ["users.id"], name=op.f(f"fk_{table}_{column}_users"),
                                   ondelete="SET NULL")


def upgrade() -> None:
    # Human-readable codes: CLI-0001, REQ-2026-0001 (the number keeps increasing across years).
    op.execute("CREATE SEQUENCE client_code_seq START 1")
    op.execute("CREATE SEQUENCE requirement_code_seq START 1")

    op.create_table(
        "vlsi_domains",
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("code", sa.String(60), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["parent_id"], ["vlsi_domains.id"], name=op.f("fk_vlsi_domains_parent_id_vlsi_domains"),
                                ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vlsi_domains")),
        sa.UniqueConstraint("code", name=op.f("uq_vlsi_domains_code")),
    )

    op.create_table(
        "skills",
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("vendor", sa.String(60), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("category IN ('skill', 'tool', 'language', 'methodology', 'protocol')",
                           name=op.f("ck_skills_category_valid")),
        _user_fk("skills", "created_by"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_skills")),
    )
    op.create_index("uq_skills_name_lower", "skills", [sa.text("lower(name)")], unique=True)

    op.create_table(
        "skill_aliases",
        sa.Column("alias", sa.String(100), nullable=False),
        sa.Column("skill_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("alias = lower(alias)", name=op.f("ck_skill_aliases_alias_lowercase")),
        sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], name=op.f("fk_skill_aliases_skill_id_skills"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("alias", name=op.f("pk_skill_aliases")),
    )
    op.create_index(op.f("ix_skill_aliases_skill_id"), "skill_aliases", ["skill_id"])

    op.create_table(
        "clients",
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("industry", sa.String(120), nullable=True),
        sa.Column("website", sa.String(255), nullable=True),
        sa.Column("location", sa.String(200), nullable=True),
        sa.Column("status", sa.String(20), server_default="active", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("account_owner_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("status IN ('active','inactive')", name=op.f("ck_clients_status_valid")),
        _user_fk("clients", "account_owner_id"),
        _user_fk("clients", "created_by"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clients")),
        sa.UniqueConstraint("code", name=op.f("uq_clients_code")),
    )
    op.create_index("uq_clients_name_lower", "clients", [sa.text("lower(name)")], unique=True)

    op.create_table(
        "client_contacts",
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("designation", sa.String(120), nullable=True),
        sa.Column("email", sa.String(254), nullable=True),
        sa.Column("phone", sa.String(30), nullable=True),
        sa.Column("is_primary", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], name=op.f("fk_client_contacts_client_id_clients"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_client_contacts")),
    )
    op.create_index(op.f("ix_client_contacts_client_id"), "client_contacts", ["client_id"])

    op.create_table(
        "stored_files",
        sa.Column("storage_key", sa.String(80), nullable=False),
        sa.Column("original_name", sa.String(255), nullable=False),
        sa.Column("media_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.LargeBinary(32), nullable=False),
        sa.Column("scan_status", sa.String(20), nullable=False),
        sa.Column("scan_detail", sa.String(200), nullable=True),
        sa.Column("uploaded_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("scan_status IN ('clean', 'infected', 'not_scanned', 'error')",
                           name=op.f("ck_stored_files_scan_status_valid")),
        sa.CheckConstraint("size_bytes >= 0", name=op.f("ck_stored_files_size_nonneg")),
        _user_fk("stored_files", "uploaded_by"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stored_files")),
        sa.UniqueConstraint("storage_key", name=op.f("uq_stored_files_storage_key")),
    )
    op.create_index(op.f("ix_stored_files_sha256"), "stored_files", ["sha256"])

    op.create_table(
        "job_requirements",
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        sa.Column("priority", sa.String(20), server_default="medium", nullable=False),
        sa.Column("domain_id", sa.Uuid(), nullable=True),
        sa.Column("subdomain_id", sa.Uuid(), nullable=True),
        sa.Column("exp_min", sa.Numeric(4, 1), nullable=True),
        sa.Column("exp_max", sa.Numeric(4, 1), nullable=True),
        sa.Column("ctc_min", sa.Numeric(12, 0), nullable=True),
        sa.Column("ctc_max", sa.Numeric(12, 0), nullable=True),
        sa.Column("currency", sa.String(3), server_default="INR", nullable=False),
        sa.Column("locations", pg.ARRAY(sa.String(100)), server_default="{}", nullable=False),
        sa.Column("work_mode", sa.String(20), server_default="onsite", nullable=False),
        sa.Column("employment_type", sa.String(20), server_default="full_time", nullable=False),
        sa.Column("vacancies", sa.Integer(), server_default="1", nullable=False),
        sa.Column("notice_max_days", sa.Integer(), nullable=True),
        sa.Column("education", sa.String(300), nullable=True),
        sa.Column("deadline", sa.Date(), nullable=True),
        sa.Column("sourcing_target", sa.Integer(), nullable=True),
        sa.Column("jd_text", sa.Text(), nullable=True),
        sa.Column("internal_notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("activated_at", TSTZ, nullable=True),
        sa.Column("activated_by", sa.Uuid(), nullable=True),
        sa.Column("closed_at", TSTZ, nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("status IN ('draft', 'active', 'on_hold', 'closed', 'cancelled')",
                           name=op.f("ck_job_requirements_status_valid")),
        sa.CheckConstraint("priority IN ('low', 'medium', 'high', 'critical')",
                           name=op.f("ck_job_requirements_priority_valid")),
        sa.CheckConstraint("work_mode IN ('onsite', 'hybrid', 'remote')", name=op.f("ck_job_requirements_work_mode_valid")),
        sa.CheckConstraint("employment_type IN ('full_time', 'contract', 'contract_to_hire')",
                           name=op.f("ck_job_requirements_employment_type_valid")),
        sa.CheckConstraint("exp_min IS NULL OR exp_max IS NULL OR exp_min <= exp_max",
                           name=op.f("ck_job_requirements_exp_range")),
        sa.CheckConstraint("ctc_min IS NULL OR ctc_max IS NULL OR ctc_min <= ctc_max",
                           name=op.f("ck_job_requirements_ctc_range")),
        sa.CheckConstraint("vacancies >= 1", name=op.f("ck_job_requirements_vacancies_positive")),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], name=op.f("fk_job_requirements_client_id_clients"),
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["domain_id"], ["vlsi_domains.id"],
                                name=op.f("fk_job_requirements_domain_id_vlsi_domains"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["subdomain_id"], ["vlsi_domains.id"],
                                name=op.f("fk_job_requirements_subdomain_id_vlsi_domains"), ondelete="RESTRICT"),
        _user_fk("job_requirements", "created_by"),
        _user_fk("job_requirements", "activated_by"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_requirements")),
        sa.UniqueConstraint("code", name=op.f("uq_job_requirements_code")),
    )
    op.create_index("ix_job_requirements_status_client", "job_requirements", ["status", "client_id"])

    op.create_table(
        "requirement_skills",
        sa.Column("requirement_id", sa.Uuid(), nullable=False),
        sa.Column("skill_id", sa.Uuid(), nullable=False),
        sa.Column("importance", sa.String(20), nullable=False),
        sa.Column("min_years", sa.Numeric(4, 1), nullable=True),
        sa.CheckConstraint("importance IN ('mandatory','preferred')", name=op.f("ck_requirement_skills_importance_valid")),
        sa.CheckConstraint("min_years IS NULL OR min_years >= 0", name=op.f("ck_requirement_skills_min_years_nonneg")),
        sa.ForeignKeyConstraint(["requirement_id"], ["job_requirements.id"],
                                name=op.f("fk_requirement_skills_requirement_id_job_requirements"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], name=op.f("fk_requirement_skills_skill_id_skills"),
                                ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("requirement_id", "skill_id", name=op.f("pk_requirement_skills")),
    )
    op.create_index(op.f("ix_requirement_skills_skill_id"), "requirement_skills", ["skill_id"])

    op.create_table(
        "requirement_assignments",
        sa.Column("requirement_id", sa.Uuid(), nullable=False),
        sa.Column("recruiter_id", sa.Uuid(), nullable=False),
        sa.Column("is_lead", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("sourcing_target", sa.Integer(), nullable=True),
        sa.Column("submission_target", sa.Integer(), nullable=True),
        sa.Column("assigned_by", sa.Uuid(), nullable=True),
        sa.Column("assigned_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("unassigned_at", TSTZ, nullable=True),
        sa.Column("unassigned_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("sourcing_target IS NULL OR sourcing_target >= 0",
                           name=op.f("ck_requirement_assignments_sourcing_target_nonneg")),
        sa.CheckConstraint("submission_target IS NULL OR submission_target >= 0",
                           name=op.f("ck_requirement_assignments_submission_target_nonneg")),
        sa.ForeignKeyConstraint(["requirement_id"], ["job_requirements.id"],
                                name=op.f("fk_requirement_assignments_requirement_id_job_requirements"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["recruiter_id"], ["users.id"], name=op.f("fk_requirement_assignments_recruiter_id_users"),
                                ondelete="RESTRICT"),
        _user_fk("requirement_assignments", "assigned_by"),
        _user_fk("requirement_assignments", "unassigned_by"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_requirement_assignments")),
    )
    op.create_index("uq_requirement_assignments_current", "requirement_assignments", ["requirement_id", "recruiter_id"],
                    unique=True, postgresql_where=sa.text("unassigned_at IS NULL"))
    op.create_index("ix_requirement_assignments_recruiter_current", "requirement_assignments", ["recruiter_id"],
                    postgresql_where=sa.text("unassigned_at IS NULL"))

    op.create_table(
        "requirement_documents",
        sa.Column("requirement_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(20), server_default="jd", nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["requirement_id"], ["job_requirements.id"],
                                name=op.f("fk_requirement_documents_requirement_id_job_requirements"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["file_id"], ["stored_files.id"], name=op.f("fk_requirement_documents_file_id_stored_files"),
                                ondelete="RESTRICT"),
        _user_fk("requirement_documents", "uploaded_by"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_requirement_documents")),
    )
    op.create_index(op.f("ix_requirement_documents_requirement_id"), "requirement_documents", ["requirement_id"])

    op.create_table(
        "requirement_status_history",
        sa.Column("requirement_id", sa.Uuid(), nullable=False),
        sa.Column("from_status", sa.String(20), nullable=True),
        sa.Column("to_status", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("changed_by", sa.Uuid(), nullable=True),
        sa.Column("changed_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["requirement_id"], ["job_requirements.id"],
                                name=op.f("fk_requirement_status_history_requirement_id_job_requirements"),
                                ondelete="CASCADE"),
        _user_fk("requirement_status_history", "changed_by"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_requirement_status_history")),
    )
    op.create_index("ix_requirement_status_history_req", "requirement_status_history", ["requirement_id", "changed_at"])


def downgrade() -> None:
    for table in ("requirement_status_history", "requirement_documents", "requirement_assignments",
                  "requirement_skills", "job_requirements", "stored_files", "client_contacts", "clients",
                  "skill_aliases", "skills", "vlsi_domains"):
        op.drop_table(table)
    op.execute("DROP SEQUENCE IF EXISTS requirement_code_seq")
    op.execute("DROP SEQUENCE IF EXISTS client_code_seq")
