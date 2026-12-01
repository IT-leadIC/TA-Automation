"""Recruiters see every candidate's contact details (answer to Q6, ADR-017 revised).

Data only. A fresh database gets the grant from the permission sync; an existing one gets it
here, because the sync never changes grants on roles that already exist. Administrators can
still remove it from the Recruiter role, and the audited reveal then applies again.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

GRANT = """
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id FROM roles r, permissions p
WHERE r.code = 'recruiter' AND p.code = 'candidate.view_contact'
ON CONFLICT DO NOTHING
"""


def upgrade() -> None:
    op.execute(GRANT)


def downgrade() -> None:
    op.execute("""
        DELETE FROM role_permissions
        WHERE role_id IN (SELECT id FROM roles WHERE code = 'recruiter')
          AND permission_id IN (SELECT id FROM permissions WHERE code = 'candidate.view_contact')
    """)
