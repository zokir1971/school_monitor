"""Append-only history of school administrator delegations."""
from datetime import datetime,timezone
from sqlalchemy import String,DateTime,ForeignKey,CheckConstraint,Index
from sqlalchemy.orm import Mapped,mapped_column
from app.db.base import Base

class SchoolAdminAccessEvent(Base):
    __tablename__='school_admin_access_events'
    __table_args__=(CheckConstraint("action IN ('grant','revoke','register')",name='ck_school_admin_event_action'),
        CheckConstraint("previous_role IN ('','school_admin','school_staff','teacher') AND next_role IN ('school_admin','school_staff','teacher') AND previous_role<>next_role",name='ck_school_admin_event_roles'),
        Index('ix_school_admin_event_school_user','school_id','target_user_id','id'))
    id:Mapped[int]=mapped_column(primary_key=True)
    school_id:Mapped[int]=mapped_column(ForeignKey('schools.id',ondelete='RESTRICT'))
    target_user_id:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    actor_user_id:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    action:Mapped[str]=mapped_column(String(8))
    previous_role:Mapped[str]=mapped_column(String(20))
    next_role:Mapped[str]=mapped_column(String(20))
    changed_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=lambda:datetime.now(timezone.utc))
