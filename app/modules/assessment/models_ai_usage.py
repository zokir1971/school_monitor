"""Generation ledger survives deletion of drafts; reservations bound concurrency."""
from datetime import date, datetime
from sqlalchemy import Integer, String, Date, DateTime, ForeignKey, CheckConstraint, Index, func
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base


class UserAIMonthlyLimit(Base):
    __tablename__ = 'user_ai_monthly_limits'
    __table_args__ = (CheckConstraint('monthly_limit BETWEEN 0 AND 1000', name='ck_user_ai_limit'),)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'), primary_key=True)
    monthly_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    changed_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AIGenerationUsage(Base):
    __tablename__ = 'ai_generation_usage'
    __table_args__ = (CheckConstraint("state IN ('reserved','used','released')", name='ck_ai_usage_state'),
                     Index('ix_ai_usage_user_month', 'user_id', 'period_start', 'state'))
    operation_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    state: Mapped[str] = mapped_column(String(12), nullable=False)
    lease_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
