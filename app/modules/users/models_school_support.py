"""Minimal actor audit: no form bodies, query strings, credentials or personal records."""
from sqlalchemy import Table, Column, Integer, String, DateTime, ForeignKey, Index, func
from app.db.base import Base

school_support_audit = Table(
    "school_support_audit", Base.metadata,
    Column("id", Integer, primary_key=True),
    Column("actor_user_id", Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    Column("school_id", Integer, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False),
    Column("context_id", String(32), nullable=False),
    Column("action", String(16), nullable=False),
    Column("method", String(10), nullable=False),
    Column("path", String(300), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Index("ix_school_support_audit_school_created", "school_id", "created_at"),
    Index("ix_school_support_audit_actor_created", "actor_user_id", "created_at"),
)
