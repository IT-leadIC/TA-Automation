"""Candidate talent database and recruitment pipeline.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TSTZ = sa.DateTime(timezone=True)


def _fk(table: str, column: str, target: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([column], [f"{target}.id"], name=op.f(f"fk_{table}_{column}_{target}"),
                                   ondelete=ondelete)


def _pk(table: str, *cols: str) -> sa.PrimaryKeyConstraint:
    return sa.PrimaryKeyConstraint(*(cols or ("id",)), name=op.f(f"pk_{table}"))


def _ck(table: str, name: str, sql: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(sql, name=op.f(f"ck_{table}_{name}"))


def _ix(table: str, column: str) -> None:
    op.create_index(op.f(f"ix_{table}_{column}"), table, [column])


def upgrade() -> None:
    # Trigram matching for candidate names (search now, fuzzy duplicate detection in Phase 5).
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE SEQUENCE candidate_code_seq START 1")

    op.create_table(
        "pipeline_stages",
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("required_permission", sa.String(80), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _ck("pipeline_stages", "category_valid",
            "category IN ('open', 'active', 'success', 'closed_negative', 'closed_neutral')"),
        _pk("pipeline_stages"),
        sa.UniqueConstraint("code", name=op.f("uq_pipeline_stages_code")),
    )

    t = "candidates"
    op.create_table(
        t,
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), server_default="active", nullable=False),
        sa.Column("merged_into_id", sa.Uuid(), nullable=True),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("primary_email", sa.String(254), nullable=True),
        sa.Column("primary_phone", sa.String(20), nullable=True),
        sa.Column("linkedin_url", sa.String(300), nullable=True),
        sa.Column("current_location", sa.String(120), nullable=True),
        sa.Column("preferred_locations", pg.ARRAY(sa.String(100)), server_default="{}", nullable=False),
        sa.Column("total_exp_years", sa.Numeric(4, 1), nullable=True),
        sa.Column("relevant_exp_years", sa.Numeric(4, 1), nullable=True),
        sa.Column("current_employer", sa.String(200), nullable=True),
        sa.Column("current_title", sa.String(200), nullable=True),
        sa.Column("domain_id", sa.Uuid(), nullable=True),
        sa.Column("subdomain_id", sa.Uuid(), nullable=True),
        sa.Column("current_ctc", sa.Numeric(12, 0), nullable=True),
        sa.Column("expected_ctc", sa.Numeric(12, 0), nullable=True),
        sa.Column("notice_days", sa.Integer(), nullable=True),
        sa.Column("availability", sa.String(20), server_default="unknown", nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("owner_recruiter_id", sa.Uuid(), nullable=True),
        sa.Column("do_not_contact", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("last_verified_at", TSTZ, nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("search_doc", pg.TSVECTOR(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TSTZ, server_default=sa.func.now(), nullable=False),
        _ck(t, "status_valid", "status IN ('active', 'merged', 'anonymised')"),
        _ck(t, "availability_valid",
            "availability IN ('immediate', 'serving_notice', 'open', 'not_looking', 'unknown')"),
        _ck(t, "total_exp_nonneg", "total_exp_years IS NULL OR total_exp_years >= 0"),
        _ck(t, "relevant_exp_nonneg", "relevant_exp_years IS NULL OR relevant_exp_years >= 0"),
        _ck(t, "notice_nonneg", "notice_days IS NULL OR notice_days >= 0"),
        _fk(t, "merged_into_id", "candidates", "RESTRICT"),
        sa.ForeignKeyConstraint(["domain_id"], ["vlsi_domains.id"], name=op.f("fk_candidates_domain_id_vlsi_domains"),
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["subdomain_id"], ["vlsi_domains.id"],
                                name=op.f("fk_candidates_subdomain_id_vlsi_domains"), ondelete="RESTRICT"),
        _fk(t, "owner_recruiter_id", "users", "SET NULL"),
        _fk(t, "created_by", "users", "SET NULL"),
        _pk(t),
        sa.UniqueConstraint("code", name=op.f("uq_candidates_code")),
    )
    op.create_index("ix_candidates_search_doc", t, ["search_doc"], postgresql_using="gin")
    op.create_index("ix_candidates_full_name_trgm", t, ["full_name"], postgresql_using="gin",
                    postgresql_ops={"full_name": "gin_trgm_ops"})
    op.create_index("ix_candidates_active_domain", t, ["domain_id"], postgresql_where=sa.text("status = 'active'"))
    op.create_index("ix_candidates_owner", t, ["owner_recruiter_id"])

    t = "candidate_identifiers"
    op.create_table(
        t,
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("value", sa.String(300), nullable=False),
        sa.Column("is_primary", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _ck(t, "kind_valid", "kind IN ('email', 'phone', 'linkedin')"),
        _fk(t, "candidate_id", "candidates", "CASCADE"),
        _pk(t),
    )
    op.create_index("ix_candidate_identifiers_lookup", t, ["kind", "value"])
    _ix(t, "candidate_id")

    t = "candidate_sources"
    op.create_table(
        t,
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("external_id", sa.String(120), nullable=True),
        sa.Column("external_url", sa.String(500), nullable=True),
        sa.Column("requirement_id", sa.Uuid(), nullable=True),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("sourced_by", sa.Uuid(), nullable=True),
        sa.Column("sourced_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _ck(t, "source_valid", "source IN ('naukri', 'linkedin', 'weekday', 'referral', 'internal', 'direct', 'other')"),
        _fk(t, "candidate_id", "candidates", "CASCADE"),
        _fk(t, "requirement_id", "job_requirements", "SET NULL"),
        _fk(t, "sourced_by", "users", "SET NULL"),
        _pk(t),
    )
    _ix(t, "candidate_id")

    t = "candidate_resumes"
    op.create_table(
        t,
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("extracted_text", sa.Text(), nullable=True),
        sa.Column("uploaded_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _fk(t, "candidate_id", "candidates", "CASCADE"),
        _fk(t, "file_id", "stored_files", "RESTRICT"),
        _fk(t, "uploaded_by", "users", "SET NULL"),
        _pk(t),
    )
    op.create_index("uq_candidate_resumes_current", t, ["candidate_id"], unique=True,
                    postgresql_where=sa.text("is_current"))
    _ix(t, "candidate_id")

    t = "candidate_skills"
    op.create_table(
        t,
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("skill_id", sa.Uuid(), nullable=False),
        sa.Column("years", sa.Numeric(4, 1), nullable=True),
        sa.Column("evidence", sa.String(20), server_default="recruiter", nullable=False),
        _ck(t, "years_nonneg", "years IS NULL OR years >= 0"),
        _ck(t, "evidence_valid", "evidence IN ('recruiter','resume','ai')"),
        _fk(t, "candidate_id", "candidates", "CASCADE"),
        _fk(t, "skill_id", "skills", "RESTRICT"),
        _pk(t, "candidate_id", "skill_id"),
    )
    _ix(t, "skill_id")

    t = "candidate_employments"
    op.create_table(
        t,
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("employer", sa.String(200), nullable=False),
        sa.Column("title", sa.String(200), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _fk(t, "candidate_id", "candidates", "CASCADE"),
        _pk(t),
    )
    _ix(t, "candidate_id")

    t = "candidate_educations"
    op.create_table(
        t,
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("degree", sa.String(120), nullable=False),
        sa.Column("specialisation", sa.String(120), nullable=True),
        sa.Column("institute", sa.String(200), nullable=True),
        sa.Column("grad_year", sa.Integer(), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _fk(t, "candidate_id", "candidates", "CASCADE"),
        _pk(t),
    )
    _ix(t, "candidate_id")

    t = "candidate_consents"
    op.create_table(
        t,
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(20), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("evidence", sa.String(500), nullable=True),
        sa.Column("recorded_by", sa.Uuid(), nullable=True),
        sa.Column("recorded_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _ck(t, "purpose_valid", "purpose IN ('recruitment', 'talent_pool', 'marketing')"),
        _ck(t, "channel_valid", "channel IN ('email', 'phone', 'whatsapp', 'any')"),
        _ck(t, "state_valid", "state IN ('granted', 'withdrawn')"),
        _fk(t, "candidate_id", "candidates", "CASCADE"),
        _fk(t, "recorded_by", "users", "SET NULL"),
        _pk(t),
    )
    _ix(t, "candidate_id")

    t = "candidate_contact_reveals"
    op.create_table(
        t,
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False),
        sa.Column("revealed_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _fk(t, "candidate_id", "candidates", "CASCADE"),
        _fk(t, "user_id", "users", "CASCADE"),
        _pk(t),
    )
    op.create_index("ix_candidate_contact_reveals_lookup", t, ["candidate_id", "user_id", "revealed_at"])

    t = "candidate_applications"
    op.create_table(
        t,
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("requirement_id", sa.Uuid(), nullable=False),
        sa.Column("stage_id", sa.Uuid(), nullable=False),
        sa.Column("recruiter_id", sa.Uuid(), nullable=True),
        sa.Column("origin", sa.String(20), server_default="added", nullable=False),
        sa.Column("match_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("stage_changed_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TSTZ, server_default=sa.func.now(), nullable=False),
        _ck(t, "origin_valid", "origin IN ('sourced', 'rediscovered', 'referral', 'applied', 'added')"),
        _fk(t, "candidate_id", "candidates", "RESTRICT"),
        _fk(t, "requirement_id", "job_requirements", "RESTRICT"),
        _fk(t, "stage_id", "pipeline_stages", "RESTRICT"),
        _fk(t, "recruiter_id", "users", "SET NULL"),
        _fk(t, "created_by", "users", "SET NULL"),
        _pk(t),
    )
    op.create_index("uq_candidate_applications_pair", t, ["candidate_id", "requirement_id"], unique=True)
    op.create_index("ix_candidate_applications_requirement_stage", t, ["requirement_id", "stage_id"])
    op.create_index("ix_candidate_applications_recruiter_stage", t, ["recruiter_id", "stage_id"])

    t = "candidate_status_history"
    op.create_table(
        t,
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("from_stage_id", sa.Uuid(), nullable=True),
        sa.Column("to_stage_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("changed_by", sa.Uuid(), nullable=True),
        sa.Column("changed_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _fk(t, "application_id", "candidate_applications", "CASCADE"),
        sa.ForeignKeyConstraint(["from_stage_id"], ["pipeline_stages.id"],
                                name=op.f("fk_candidate_status_history_from_stage_id_pipeline_stages"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["to_stage_id"], ["pipeline_stages.id"],
                                name=op.f("fk_candidate_status_history_to_stage_id_pipeline_stages"), ondelete="RESTRICT"),
        _fk(t, "changed_by", "users", "SET NULL"),
        _pk(t),
    )
    op.create_index("ix_candidate_status_history_application", t, ["application_id", "changed_at"])
    op.create_index("ix_candidate_status_history_to_stage", t, ["to_stage_id", "changed_at"])

    t = "candidate_notes"
    op.create_table(
        t,
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", TSTZ, server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _fk(t, "candidate_id", "candidates", "CASCADE"),
        _fk(t, "application_id", "candidate_applications", "SET NULL"),
        _fk(t, "author_id", "users", "SET NULL"),
        _pk(t),
    )
    _ix(t, "candidate_id")


def downgrade() -> None:
    for table in ("candidate_notes", "candidate_status_history", "candidate_applications",
                  "candidate_contact_reveals", "candidate_consents", "candidate_educations", "candidate_employments",
                  "candidate_skills", "candidate_resumes", "candidate_sources", "candidate_identifiers", "candidates",
                  "pipeline_stages"):
        op.drop_table(table)
    op.execute("DROP SEQUENCE IF EXISTS candidate_code_seq")
