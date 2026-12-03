"""School-scoped explicit student sex and deterministic subgroup membership."""
import hashlib,json
from sqlalchemy import select
from app.modules.education.models import SchoolStudent as Student,SchoolStudentEnrollment as Enrollment,SchoolClass,SchoolSubjectSubgroup as Group,SchoolSubjectSubgroupMember as Member
from app.modules.education.repositories.school_scope_repo import SchoolScopeRepo
from app.modules.education.services.grouping_policy_service import error

def allocation(students):
    if any(s.sex not in ('male','female')for s in students):error('sex_missing')
    return {s.id:1 if s.sex=='male'else 2 for s in students}

def version(students):return hashlib.sha256(json.dumps(sorted((s.id,s.sex)for s in students)).encode()).hexdigest()

async def roster(db,school_id,class_id):
    return list((await db.scalars(select(Student).join(Enrollment,(Enrollment.student_id==Student.id)&(Enrollment.school_id==Student.school_id)).where(Enrollment.school_id==school_id,Enrollment.school_class_id==class_id,Enrollment.is_active.is_(True),Student.is_active.is_(True)))).all())

async def save(db,school_id,year,class_id,selections,expected):
    await SchoolScopeRepo.lock_import(db,school_id=school_id)
    c=await db.scalar(select(SchoolClass).where(SchoolClass.id==class_id,SchoolClass.school_id==school_id,SchoolClass.academic_year_start==year,SchoolClass.is_active.is_(True)))
    if not c:error('sex_stale')
    students=await roster(db,school_id,class_id)
    if expected!=version(students)or set(selections)!={s.id for s in students}or any(v not in ('male','female','')for v in selections.values()):error('sex_stale')
    for s in students:s.sex=selections[s.id]or None
    await db.flush()
    from app.modules.education.helpers.study_plan_i18n import translator
    from app.core.ui_locale_context import ui_locale
    return dict(warnings=[translator(ui_locale.get())('sex_updated')])

async def check_current(db,school_id,class_id,offer):
    wanted=allocation(await roster(db,school_id,class_id))
    actual=dict((await db.execute(select(Member.student_id,Group.number).join(Group,Group.id==Member.subgroup_id).where(Member.school_id==school_id,Member.class_subject_id==offer.id,Member.is_active.is_(True),Group.is_active.is_(True)))).all())
    if wanted!=actual:error('grouping_pending')
