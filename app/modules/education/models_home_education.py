"""School-owned individual education periods and versioned home study plans."""
from sqlalchemy import Integer,String,Text,Boolean,Date,DateTime,Numeric,ForeignKey,ForeignKeyConstraint,UniqueConstraint,CheckConstraint,Index,text
from sqlalchemy.orm import Mapped,mapped_column
from app.db.base import Base

class HomeEducation(Base):
    __tablename__='education_home_periods'
    __table_args__=(UniqueConstraint('id','school_id',name='uq_home_period_school'),ForeignKeyConstraint(['student_id','school_id'],['school_students.id','school_students.school_id'],ondelete='RESTRICT',name='fk_home_student_school'),ForeignKeyConstraint(['school_class_id','school_id'],['school_classes.id','school_classes.school_id'],ondelete='RESTRICT',name='fk_home_class_school'),CheckConstraint('starts_on<=ends_on AND academic_year_start BETWEEN 2000 AND 2100',name='ck_home_period_dates'),CheckConstraint("language IN ('kz','ru','uz','ug','tg') AND track IN ('','emn','ogn') AND profile IN ('general','special','mild','moderate')",name='ck_home_period_context'),Index('ix_home_period_scope','school_id','school_class_id','starts_on','ends_on'),Index('ix_home_period_student','school_id','student_id'))
    id:Mapped[int]=mapped_column(primary_key=True)
    school_id:Mapped[int]=mapped_column(ForeignKey('schools.id',ondelete='RESTRICT'))
    student_id:Mapped[int]=mapped_column(Integer)
    school_class_id:Mapped[int]=mapped_column(Integer)
    academic_year_start:Mapped[int]=mapped_column(Integer)
    language:Mapped[str]=mapped_column(String(5))
    track:Mapped[str]=mapped_column(String(10),default='')
    profile:Mapped[str]=mapped_column(String(16),default='general')
    starts_on:Mapped[object]=mapped_column(Date)
    ends_on:Mapped[object]=mapped_column(Date)
    original_ends_on:Mapped[object]=mapped_column(Date)
    is_cancelled:Mapped[bool]=mapped_column(Boolean,default=False,server_default=text('false'))
    changed_by:Mapped[int|None]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    changed_at:Mapped[object|None]=mapped_column(DateTime(timezone=True))
    change_basis:Mapped[str]=mapped_column(String(500),default='',server_default='')
    basis:Mapped[str]=mapped_column(String(500))
    created_by:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))

class HomeStudyPlan(Base):
    __tablename__='education_home_plans'
    __table_args__=(ForeignKeyConstraint(['period_id','school_id'],['education_home_periods.id','education_home_periods.school_id'],ondelete='RESTRICT',name='fk_home_plan_owner'),UniqueConstraint('period_id','revision',name='uq_home_plan_revision'),UniqueConstraint('id','version_id',name='uq_home_plan_version'),CheckConstraint("status IN ('draft','approved','superseded') AND revision>0",name='ck_home_plan_status'),Index('uq_home_plan_approved','period_id',unique=True,postgresql_where=text("status='approved'"),sqlite_where=text("status='approved'")),Index('uq_home_plan_draft','period_id',unique=True,postgresql_where=text("status='draft'"),sqlite_where=text("status='draft'")))
    id:Mapped[int]=mapped_column(primary_key=True)
    school_id:Mapped[int]=mapped_column(ForeignKey('schools.id',ondelete='RESTRICT'))
    period_id:Mapped[int]=mapped_column(Integer)
    version_id:Mapped[int]=mapped_column(ForeignKey('education_curriculum_versions.id',ondelete='RESTRICT'))
    revision:Mapped[int]=mapped_column(Integer)
    status:Mapped[str]=mapped_column(String(12),default='draft')
    redistribution_basis:Mapped[str]=mapped_column(String(1000),default='')
    created_by:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    approved_by:Mapped[int|None]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    approved_at:Mapped[object|None]=mapped_column(DateTime(timezone=True))

class HomeStudyPlanLine(Base):
    __tablename__='education_home_plan_lines'
    __table_args__=(ForeignKeyConstraint(['plan_id','version_id'],['education_home_plans.id','education_home_plans.version_id'],ondelete='RESTRICT',name='fk_home_line_plan'),ForeignKeyConstraint(['version_line_id','version_id'],['education_curriculum_version_lines.id','education_curriculum_version_lines.version_id'],ondelete='RESTRICT',name='fk_home_line_norm'),UniqueConstraint('plan_id','version_line_id',name='uq_home_line_norm'),CheckConstraint('weekly>=0 AND weekly<=80 AND annual>=0 AND annual<=5000',name='ck_home_line_hours'))
    id:Mapped[int]=mapped_column(primary_key=True)
    plan_id:Mapped[int]=mapped_column(Integer,index=True)
    version_id:Mapped[int]=mapped_column(Integer)
    version_line_id:Mapped[int]=mapped_column(Integer)
    weekly:Mapped[object]=mapped_column(Numeric(7,2))
    annual:Mapped[object]=mapped_column(Numeric(9,2))
    course_name:Mapped[str|None]=mapped_column(String(255))


class HomeTeacherAssignment(Base):
    __tablename__='education_home_teachers'
    __table_args__=(ForeignKeyConstraint(['period_id','school_id'],['education_home_periods.id','education_home_periods.school_id'],ondelete='RESTRICT',name='fk_home_teacher_period_school'),ForeignKeyConstraint(['staff_member_id','school_id'],['school_staff_members.id','school_staff_members.school_id'],ondelete='RESTRICT',name='fk_home_teacher_staff_school'),CheckConstraint('unassigned_at IS NULL OR unassigned_at>=assigned_at',name='ck_home_teacher_dates'),Index('uq_home_teacher_active','period_id','version_line_id',unique=True,postgresql_where=text('is_active'),sqlite_where=text('is_active')),Index('ix_home_teacher_school','school_id','is_active'))
    id:Mapped[int]=mapped_column(primary_key=True)
    school_id:Mapped[int]=mapped_column(ForeignKey('schools.id',ondelete='RESTRICT'))
    period_id:Mapped[int]=mapped_column(Integer)
    version_line_id:Mapped[int]=mapped_column(ForeignKey('education_curriculum_version_lines.id',ondelete='RESTRICT'))
    staff_member_id:Mapped[int]=mapped_column(Integer)
    is_active:Mapped[bool]=mapped_column(Boolean,default=True,server_default=text('true'))
    assigned_by:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    assigned_at:Mapped[object]=mapped_column(DateTime(timezone=True))
    unassigned_at:Mapped[object|None]=mapped_column(DateTime(timezone=True))
