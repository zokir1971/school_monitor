"""Server-side, owner-bound review of a normative package before catalogue writes."""
from datetime import datetime
from sqlalchemy import String,Integer,ForeignKey,DateTime,CheckConstraint,func
from sqlalchemy.orm import Mapped,mapped_column
from sqlalchemy.dialects.postgresql import JSONB
from app.db.base import Base

class CurriculumImport(Base):
    __tablename__='education_curriculum_imports'
    __table_args__=(CheckConstraint("status IN ('preview','applied')",name='ck_edu_import_status'),)
    id:Mapped[int]=mapped_column(primary_key=True)
    owner_id:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'),index=True)
    filename:Mapped[str]=mapped_column(String(255))
    source_sha256:Mapped[str]=mapped_column(String(64))
    payload:Mapped[dict]=mapped_column(JSONB)
    mapping:Mapped[dict]=mapped_column(JSONB,default=dict)
    checked_revision:Mapped[str|None]=mapped_column(String(64))
    status:Mapped[str]=mapped_column(String(12),default='preview')
    result:Mapped[dict]=mapped_column(JSONB,default=dict)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())
