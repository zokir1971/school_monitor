from app.modules.education.services.subject_options import subject_order
from sqlalchemy import select,func
from app.modules.education.models_study_plans import CurriculumVersion as Version,CurriculumVersionLine as Norm,SchoolStudyPlan as Plan,SchoolStudyPlanLine as Allocation
from app.modules.education.models import SchoolClass,Subject,SchoolClassSubject

class StudyPlanRepo:
    @staticmethod
    async def versions(db):return list((await db.scalars(select(Version).order_by(Version.id.desc()))).all())
    @staticmethod
    async def version(db,vid,lock=False):
        q=select(Version).where(Version.id==vid)
        return await db.scalar(q.with_for_update().execution_options(populate_existing=True)if lock else q)
    @staticmethod
    async def norms(db,vid):return list((await db.scalars(select(Norm).where(Norm.version_id==vid).order_by(Norm.id))).all())
    @staticmethod
    async def subjects(db):return list((await db.scalars(select(Subject).where(Subject.is_active.is_(True)).order_by(*subject_order()))).all())
    @staticmethod
    async def classes(db,sid,year):return list((await db.scalars(select(SchoolClass).where(SchoolClass.school_id==sid,SchoolClass.academic_year_start==year,SchoolClass.is_active.is_(True)).order_by(SchoolClass.grade_level,SchoolClass.letter))).all())
    @staticmethod
    async def school_class(db,sid,cid,lock=False):
        q=select(SchoolClass).where(SchoolClass.id==cid,SchoolClass.school_id==sid,SchoolClass.is_active.is_(True))
        return await db.scalar(q.with_for_update().execution_options(populate_existing=True)if lock else q)
    @staticmethod
    async def plan(db,sid,pid,lock=False):
        q=select(Plan).where(Plan.id==pid,Plan.school_id==sid)
        return await db.scalar(q.with_for_update().execution_options(populate_existing=True)if lock else q)
    @staticmethod
    async def plans(db,sid,class_ids):return list((await db.scalars(select(Plan).where(Plan.school_id==sid,Plan.class_id.in_(class_ids)).order_by(Plan.revision.desc()))).all())
    @staticmethod
    async def class_plans(db,cid):return list((await db.scalars(select(Plan).where(Plan.class_id==cid).order_by(Plan.revision.desc()))).all())
    @staticmethod
    async def allocations(db,pid):return list((await db.scalars(select(Allocation).where(Allocation.plan_id==pid).order_by(Allocation.id))).all())
    @staticmethod
    async def offers(db,sid,cid):return set((await db.scalars(select(SchoolClassSubject.subject_id).where(SchoolClassSubject.school_id==sid,SchoolClassSubject.school_class_id==cid,SchoolClassSubject.is_active.is_(True)))).all())
    @staticmethod
    async def next_revision(db,code):return (await db.scalar(select(func.max(Version.revision)).where(Version.code==code))or 0)+1
