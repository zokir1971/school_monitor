"""Immutable teacher text/audio pairs; only confirmed sources enter a task."""
from datetime import datetime
from sqlalchemy import String, Text, Integer, ForeignKey, CheckConstraint, DateTime, Index, func
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base

class ListeningSource(Base):
    __tablename__ = 'question_bank_listening_sources'
    __table_args__ = (
        CheckConstraint("language IN ('kk','ru','en')",name='ck_listening_language'),
        CheckConstraint("state IN ('running','ready','confirmed','failed')",name='ck_listening_state'),
        Index('ix_listening_owner_created','user_id','created_at'),
    )
    id: Mapped[str] = mapped_column(String(32),primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer,ForeignKey('users.id',ondelete='RESTRICT'),nullable=False)
    subject_id: Mapped[int] = mapped_column(Integer,ForeignKey('subjects.id',ondelete='RESTRICT'),nullable=False)
    language: Mapped[str] = mapped_column(String(2),nullable=False)
    text: Mapped[str] = mapped_column(Text,nullable=False)
    text_hash: Mapped[str] = mapped_column(String(64),nullable=False)
    object_key: Mapped[str | None] = mapped_column(String(255))
    spoken_text: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(12),nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80),nullable=False)
    voice: Mapped[str] = mapped_column(String(40),nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),server_default=func.now(),nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
