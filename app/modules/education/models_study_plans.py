"""Versioned normative curricula and school working plans. Existing teaching assignments are untouched."""
from __future__ import annotations
from datetime import datetime
from decimal import Decimal
from sqlalchemy import Integer,String,Text,Boolean,Numeric,DateTime,ForeignKey,ForeignKeyConstraint,UniqueConstraint,CheckConstraint,Index,func,text
from sqlalchemy.orm import Mapped,mapped_column
from app.db.base import Base

class CurriculumVersion(Base):
    __tablename__='education_curriculum_versions'
    __table_args__=(CheckConstraint("(delivery='classroom' AND home_profile='' AND NOT home_flex) OR (delivery='home' AND home_profile IN ('general','special','mild','moderate'))",name='ck_edu_cv_delivery'),UniqueConstraint('code','revision',name='uq_edu_cv_revision'),
        CheckConstraint("status IN ('draft','published')",name='ck_edu_cv_status'),
        CheckConstraint("language IN ('kz','ru','uz','ug','tg') AND grade BETWEEN 1 AND 12",name='ck_edu_cv_context'),
        CheckConstraint("track='' OR (grade IN (10,11) AND track IN ('emn','ogn'))",name='ck_edu_cv_track'),
        CheckConstraint('revision>0 AND year_from BETWEEN 2000 AND 2100 AND year_to BETWEEN year_from AND 2100',name='ck_edu_cv_years'),
        CheckConstraint('variable_weekly>=0 AND variable_annual>=0 AND total_weekly>=variable_weekly AND total_annual>=variable_annual',name='ck_edu_cv_budget'),)
    delivery:Mapped[str]=mapped_column(String(12),default='classroom',server_default='classroom')
    home_profile:Mapped[str]=mapped_column(String(16),default='',server_default='')
    home_flex:Mapped[bool]=mapped_column(Boolean,default=False,server_default=text('false'))
    id:Mapped[int]=mapped_column(primary_key=True)
    code:Mapped[str]=mapped_column(String(80))
    revision:Mapped[int]=mapped_column(Integer,default=1)
    title_ru:Mapped[str]=mapped_column(String(255))
    title_kk:Mapped[str]=mapped_column(String(255))
    legal_reference:Mapped[str]=mapped_column(String(500))
    source_url:Mapped[str]=mapped_column(String(1000))
    appendix:Mapped[str]=mapped_column(String(120))
    school_kind:Mapped[str]=mapped_column(String(120))
    language:Mapped[str]=mapped_column(String(5))
    grade:Mapped[int]=mapped_column(Integer)
    track:Mapped[str]=mapped_column(String(10),default='')
    year_from:Mapped[int]=mapped_column(Integer)
    year_to:Mapped[int]=mapped_column(Integer)
    variable_weekly:Mapped[Decimal]=mapped_column(Numeric(7,2),default=0)
    variable_annual:Mapped[Decimal]=mapped_column(Numeric(9,2),default=0)
    total_weekly:Mapped[Decimal]=mapped_column(Numeric(7,2),default=0)
    total_annual:Mapped[Decimal]=mapped_column(Numeric(9,2),default=0)
    notes_ru:Mapped[str]=mapped_column(Text,default='')
    notes_kk:Mapped[str]=mapped_column(Text,default='')
    status:Mapped[str]=mapped_column(String(12),default='draft')
    created_by:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    published_by:Mapped[int|None]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    published_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))

class CurriculumVersionLine(Base):
    __tablename__='education_curriculum_version_lines'
    __table_args__=(UniqueConstraint('version_id','subject_id','component',name='uq_edu_cvl_subject_component'),
        UniqueConstraint('id','version_id',name='uq_edu_cvl_context'),
        CheckConstraint("component IN ('invariant','variable')",name='ck_edu_cvl_component'),
        CheckConstraint('weekly>0 AND annual>0 AND weekly<=80 AND annual<=5000',name='ck_edu_cvl_hours'),)
    id:Mapped[int]=mapped_column(primary_key=True)
    version_id:Mapped[int]=mapped_column(ForeignKey('education_curriculum_versions.id',ondelete='RESTRICT'))
    subject_id:Mapped[int]=mapped_column(ForeignKey('subjects.id',ondelete='RESTRICT'))
    name_ru:Mapped[str]=mapped_column(String(255))
    name_kk:Mapped[str]=mapped_column(String(255))
    component:Mapped[str]=mapped_column(String(12))
    weekly:Mapped[Decimal]=mapped_column(Numeric(7,2))
    annual:Mapped[Decimal]=mapped_column(Numeric(9,2))
    split_policy:Mapped[str]=mapped_column(String(500),default='')

class SchoolStudyPlan(Base):
    __tablename__='education_school_study_plans'
    __table_args__=(ForeignKeyConstraint(['class_id','school_id'],['school_classes.id','school_classes.school_id'],ondelete='RESTRICT'),
        UniqueConstraint('class_id','revision',name='uq_edu_sp_revision'),
        UniqueConstraint('id','version_id',name='uq_edu_sp_version'),
        CheckConstraint("status IN ('draft','approved','superseded') AND revision>0",name='ck_edu_sp_status'),
        Index('uq_edu_sp_current_approved','class_id',unique=True,postgresql_where=text("status='approved'"),sqlite_where=text("status='approved'")),
        Index('uq_edu_sp_current_draft','class_id',unique=True,postgresql_where=text("status='draft'"),sqlite_where=text("status='draft'")),)
    id:Mapped[int]=mapped_column(primary_key=True)
    school_id:Mapped[int]=mapped_column(ForeignKey('schools.id',ondelete='RESTRICT'),index=True)
    class_id:Mapped[int]=mapped_column(Integer)
    version_id:Mapped[int]=mapped_column(ForeignKey('education_curriculum_versions.id',ondelete='RESTRICT'))
    revision:Mapped[int]=mapped_column(Integer)
    status:Mapped[str]=mapped_column(String(12),default='draft')
    created_by:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    approved_by:Mapped[int|None]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    approved_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    school_kind_confirmed:Mapped[bool]=mapped_column(Boolean,default=False)

class SchoolStudyPlanLine(Base):
    __tablename__='education_school_study_plan_lines'
    __table_args__=(ForeignKeyConstraint(['plan_id','version_id'],['education_school_study_plans.id','education_school_study_plans.version_id'],ondelete='RESTRICT'),
        ForeignKeyConstraint(['version_line_id','version_id'],['education_curriculum_version_lines.id','education_curriculum_version_lines.version_id'],ondelete='RESTRICT'),
        UniqueConstraint('plan_id','version_line_id',name='uq_edu_spl_line'),
        CheckConstraint('weekly>=0 AND annual>=0 AND weekly<=80 AND annual<=5000',name='ck_edu_spl_hours'),)
    id:Mapped[int]=mapped_column(primary_key=True)
    plan_id:Mapped[int]=mapped_column(Integer,index=True)
    version_id:Mapped[int]=mapped_column(Integer)
    version_line_id:Mapped[int]=mapped_column(Integer)
    weekly:Mapped[Decimal]=mapped_column(Numeric(7,2))
    annual:Mapped[Decimal]=mapped_column(Numeric(9,2))
    course_name:Mapped[str|None]=mapped_column(String(255),nullable=True)

class SchoolStudyPlanCourse(Base):
    __tablename__='education_school_study_plan_courses'
    __table_args__=(CheckConstraint('weekly>=0 AND annual>=0 AND weekly<=80 AND annual<=5000',name='ck_edu_course_hours'),)
    id:Mapped[int]=mapped_column(primary_key=True)
    plan_line_id:Mapped[int]=mapped_column(ForeignKey('education_school_study_plan_lines.id',ondelete='RESTRICT'),index=True)
    origin_course_id:Mapped[int|None]=mapped_column(ForeignKey('education_school_study_plan_courses.id',name='fk_school_course_origin',ondelete='RESTRICT'),nullable=True)
    name:Mapped[str]=mapped_column(String(255))
    weekly:Mapped[Decimal]=mapped_column(Numeric(7,2))
    annual:Mapped[Decimal]=mapped_column(Numeric(9,2))

class SchoolCourseTeacher(Base):
    __tablename__='education_school_course_teachers'
    __table_args__=(ForeignKeyConstraint(['school_class_id','school_id'],['school_classes.id','school_classes.school_id'],ondelete='RESTRICT'),
        CheckConstraint('unassigned_at IS NULL OR unassigned_at >= assigned_at',name='ck_school_course_teacher_dates'),
        Index('uq_school_course_teacher_active','course_id',text('coalesce(subgroup_id, 0)'),unique=True,postgresql_where=text('is_active'),sqlite_where=text('is_active')),
        Index('ix_school_course_teacher_school_class','school_id','school_class_id','is_active'),)
    id:Mapped[int]=mapped_column(primary_key=True)
    course_id:Mapped[int]=mapped_column(ForeignKey('education_school_study_plan_courses.id',ondelete='RESTRICT'))
    subgroup_id:Mapped[int|None]=mapped_column(ForeignKey('school_subject_subgroups.id',name='fk_course_teacher_subgroup',ondelete='RESTRICT'),nullable=True)
    school_id:Mapped[int]=mapped_column(Integer)
    school_class_id:Mapped[int]=mapped_column(Integer)
    staff_member_id:Mapped[int]=mapped_column(ForeignKey('school_staff_members.id',ondelete='RESTRICT'))
    teacher_name_snapshot:Mapped[str]=mapped_column(String(255))
    is_active:Mapped[bool]=mapped_column(Boolean,default=True)
    assigned_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    unassigned_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)

class SchoolForeignLanguageChoice(Base):
    __tablename__='education_school_foreign_languages'
    __table_args__=(CheckConstraint('academic_year_start BETWEEN 2000 AND 2100 AND revision>0',name='ck_school_foreign_year_revision'),
        CheckConstraint('secondary_subject_id IS NULL OR secondary_subject_id<>primary_subject_id',name='ck_school_foreign_distinct'),
        UniqueConstraint('school_id','academic_year_start','revision',name='uq_school_foreign_revision'),
        Index('uq_school_foreign_current','school_id','academic_year_start',unique=True,postgresql_where=text('is_active'),sqlite_where=text('is_active')),)
    id:Mapped[int]=mapped_column(primary_key=True)
    school_id:Mapped[int]=mapped_column(ForeignKey('schools.id',ondelete='RESTRICT'))
    academic_year_start:Mapped[int]=mapped_column(Integer)
    revision:Mapped[int]=mapped_column(Integer)
    primary_subject_id:Mapped[int]=mapped_column(ForeignKey('subjects.id',ondelete='RESTRICT'))
    secondary_subject_id:Mapped[int|None]=mapped_column(ForeignKey('subjects.id',ondelete='RESTRICT'),nullable=True)
    is_active:Mapped[bool]=mapped_column(Boolean,default=True)
    changed_by:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    changed_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))

class SchoolGroupingProfile(Base):
    __tablename__='education_school_grouping_profiles'
    __table_args__=(CheckConstraint('academic_year_start BETWEEN 2000 AND 2100',name='ck_grouping_profile_year'),UniqueConstraint('school_id','academic_year_start',name='uq_school_grouping_year'),
        CheckConstraint("locality IN ('unknown','urban','rural')",name='ck_school_grouping_locality'),
        CheckConstraint("school_kind IN ('unknown','general','small','profile','specialized','special')",name='ck_school_grouping_kind'),)
    id:Mapped[int]=mapped_column(primary_key=True)
    school_id:Mapped[int]=mapped_column(ForeignKey('schools.id',ondelete='RESTRICT'))
    academic_year_start:Mapped[int]=mapped_column(Integer)
    locality:Mapped[str]=mapped_column(String(12),default='unknown')
    school_kind:Mapped[str]=mapped_column(String(16),default='unknown')
    changed_by:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    changed_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))

class SubjectGroupingPolicy(Base):
    __tablename__='education_subject_grouping_policies'
    __table_args__=(CheckConstraint("academic_year_start BETWEEN 2000 AND 2100 AND revision>0 AND length(trim(basis)) BETWEEN 1 AND 1000 AND (mode<>'locality' OR (urban_threshold IS NOT NULL AND rural_threshold IS NOT NULL AND urban_threshold BETWEEN group_count AND 1000 AND rural_threshold BETWEEN group_count AND 1000)) AND (mode<>'fixed' OR (threshold IS NOT NULL AND threshold BETWEEN group_count AND 1000)) AND (mode<>'capacity' OR (max_group_size IS NOT NULL AND max_group_size BETWEEN 2 AND 1000))",name='ck_grouping_policy_fields'),ForeignKeyConstraint(['target_class_id','target_school_id'],['school_classes.id','school_classes.school_id'],name='fk_grouping_policy_target_context',ondelete='RESTRICT'),CheckConstraint('target_class_id IS NULL OR target_school_id IS NOT NULL',name='ck_grouping_target_school'),UniqueConstraint('rule_id','academic_year_start','scope_key','revision',name='uq_subject_grouping_revision'),
        Index('uq_subject_grouping_current','rule_id','academic_year_start','scope_key',unique=True,postgresql_where=text('is_active'),sqlite_where=text('is_active')),
        CheckConstraint("mode IN ('whole','locality','fixed','always','manual','capacity','gender')",name='ck_subject_grouping_mode'),
        CheckConstraint('group_count BETWEEN 2 AND 10 AND min_group_count BETWEEN 1 AND group_count',name='ck_subject_grouping_count'),
        CheckConstraint("school_kind IN ('any','general','small','profile','specialized','special')",name='ck_subject_grouping_kind'),)
    id:Mapped[int]=mapped_column(primary_key=True)
    rule_id:Mapped[int]=mapped_column(ForeignKey('curriculum_subject_rules.id',ondelete='RESTRICT'))
    academic_year_start:Mapped[int]=mapped_column(Integer)
    school_kind:Mapped[str]=mapped_column(String(16),default='any')
    scope_key:Mapped[str]=mapped_column(String(80))
    target_school_id:Mapped[int|None]=mapped_column(ForeignKey('schools.id',ondelete='RESTRICT'),nullable=True)
    target_class_id:Mapped[int|None]=mapped_column(Integer,nullable=True)
    revision:Mapped[int]=mapped_column(Integer)
    mode:Mapped[str]=mapped_column(String(12))
    group_count:Mapped[int]=mapped_column(Integer,default=2)
    min_group_count:Mapped[int]=mapped_column(Integer,default=1)
    urban_threshold:Mapped[int|None]=mapped_column(Integer,nullable=True)
    rural_threshold:Mapped[int|None]=mapped_column(Integer,nullable=True)
    threshold:Mapped[int|None]=mapped_column(Integer,nullable=True)
    max_group_size:Mapped[int|None]=mapped_column(Integer,nullable=True)
    basis:Mapped[str]=mapped_column(String(1000))
    is_active:Mapped[bool]=mapped_column(Boolean,default=True)
    is_template:Mapped[bool]=mapped_column(Boolean,default=False)
    changed_by:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'))
    changed_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
