"""Durable previews, execution state and audit of VSHK data deletion."""
from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, CheckConstraint, Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base

def now(): return datetime.now(timezone.utc)

class PlanningDataOperation(Base):
    __tablename__ = 'planning_data_operations'
    __table_args__ = (
        CheckConstraint("kind IN ('school_reset','archive_delete','month_reset')", name='ck_planning_data_op_kind'),
        CheckConstraint("state IN ('preparing','ready','queued','running','completed','partial','failed','expired')", name='ck_planning_data_op_state'),
        CheckConstraint("(kind='month_reset' AND month_plan_id IS NOT NULL AND calendar_year IS NOT NULL AND month IS NOT NULL AND month BETWEEN 1 AND 12 AND month<>7) OR (kind<>'month_reset' AND month_plan_id IS NULL AND calendar_year IS NULL AND month IS NULL)", name='ck_planning_data_month_scope'),
        Index('ix_planning_data_op_actor', 'actor_user_id', 'created_at'),
        Index('ix_planning_data_op_state', 'state', 'created_at'),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    kind: Mapped[str] = mapped_column(String(20))
    state: Mapped[str] = mapped_column(String(20), default='preparing')
    academic_year: Mapped[str] = mapped_column(String(9))
    school_id: Mapped[int | None] = mapped_column(ForeignKey('schools.id', ondelete='RESTRICT'), nullable=True)
    month_plan_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    calendar_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)

class PlanningDataOperationItem(Base):
    __tablename__ = 'planning_data_operation_items'
    __table_args__ = (
        CheckConstraint("state IN ('preparing','ready','running','cleanup_pending','done','failed')", name='ck_planning_data_item_state'),
        Index('ix_planning_data_item_operation', 'operation_id', 'id'),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    operation_id: Mapped[str] = mapped_column(ForeignKey('planning_data_operations.id', ondelete='RESTRICT'))
    # Deliberately not a FK to the annual plan: its audit survives deletion.
    plan_id: Mapped[int] = mapped_column(Integer)
    replacement_month_plan_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    school_id: Mapped[int] = mapped_column(ForeignKey('schools.id', ondelete='RESTRICT'))
    school_name: Mapped[str] = mapped_column(Text)
    academic_year: Mapped[str] = mapped_column(String(9))
    state: Mapped[str] = mapped_column(String(20), default='preparing')
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    backup_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    backup_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    backup_purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
