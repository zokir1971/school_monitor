"""Audit superuser school support without changing users or existing school data.

Revision ID: f71b104ac671
Revises: f70b104ac670
"""
from alembic import op
import sqlalchemy as sa
revision = "f71b104ac671"
down_revision = "f70b104ac670"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("school_support_audit",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("school_id", sa.Integer(), sa.ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("context_id", sa.String(32), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("method", sa.String(10), nullable=False),
        sa.Column("path", sa.String(300), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_school_support_audit_school_created", "school_support_audit", ["school_id", "created_at"])
    op.create_index("ix_school_support_audit_actor_created", "school_support_audit", ["actor_user_id", "created_at"])


def downgrade():
    # Audit retention is deliberate; downgrading must not silently erase history.
    raise RuntimeError("Retain school_support_audit; review audit export before a schema downgrade.")
