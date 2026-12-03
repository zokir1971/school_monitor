from datetime import datetime
from sqlalchemy import ForeignKey,ForeignKeyConstraint,UniqueConstraint,Index,Integer,DateTime,Boolean,text,func
from sqlalchemy.orm import Mapped,mapped_column
from app.db.base import Base

class SchoolMethodSubject(Base):
    __tablename__='school_method_association_subjects'
    __table_args__=(ForeignKeyConstraint(['association_id','school_id'],['school_method_associations.id','school_method_associations.school_id'],name='fk_school_mo_subject_owner',ondelete='RESTRICT'),Index('uq_school_mo_subject_active','school_id','subject_id',unique=True,postgresql_where=text('is_active'),sqlite_where=text('is_active')),)
    id:Mapped[int]=mapped_column(primary_key=True)
    school_id:Mapped[int]=mapped_column(ForeignKey('schools.id',ondelete='RESTRICT'))
    subject_id:Mapped[int]=mapped_column(ForeignKey('subjects.id',ondelete='RESTRICT'))
    association_id:Mapped[int]=mapped_column(Integer)
    is_active:Mapped[bool]=mapped_column(Boolean,default=True)
    assigned_by:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    assigned_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())
    ended_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
