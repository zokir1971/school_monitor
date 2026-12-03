from datetime import datetime,timezone
from sqlalchemy import select
from app.modules.education.models_home_education import HomeEducation as Period,HomeStudyPlan as Plan,HomeStudyPlanLine as Line,HomeTeacherAssignment as Assignment
from app.modules.education.models_study_plans import CurriculumVersionLine as Norm
from app.modules.staff.models_staff_school import SchoolStaffMember as Staff
from app.modules.education.services.home_education_service import school_lock,context
from app.modules.education.services.school_plan_batch import snapshot_digest
from app.modules.education.helpers.study_plan_policy import StudyPlanError as Error
from app.modules.education.helpers.home_scope import today

async def state(db,sid,year,period_id):
    ctx=await context(db,sid,year,period_id)
    plan=next((p for p in ctx.plans if p.status=='approved'),None)
    rows=(await db.execute(select(Line,Norm).join(Norm,(Norm.id==Line.version_line_id)&(Norm.version_id==Line.version_id)).where(Line.plan_id==plan.id,Line.weekly>0).order_by(Line.id))).all()if plan else[]
    teachers=list((await db.scalars(select(Staff).where(Staff.school_id==sid,Staff.is_active.is_(True)).order_by(Staff.full_name,Staff.id))).all())
    assignments=list((await db.scalars(select(Assignment).where(Assignment.school_id==sid,Assignment.period_id==period_id,Assignment.is_active.is_(True)).order_by(Assignment.id))).all())
    bynorm={a.version_line_id:a for a in assignments}
    stamp=snapshot_digest(dict(period=ctx.period_stamp,plan_id=plan.id if plan else None,rows=[(r.id,n.id,str(r.weekly),str(r.annual),r.course_name)for r,n in rows],assignments=[(a.id,a.version_line_id,a.staff_member_id)for a in assignments],teachers=[(t.id,t.full_name)for t in teachers]))
    return dict(approved_plan=plan,rows=[dict(line=r,norm=n,assignment=bynorm.get(n.id))for r,n in rows],teachers=teachers,assignments=assignments,stamp=stamp,editable=bool(plan and ctx.enrolled and ctx.student.is_active and ctx.school_class.is_active and not ctx.period.is_cancelled and ctx.period.ends_on>=today()))

async def assign(db,sid,year,period_id,uid,selections,stamp):
    await school_lock(db,sid)
    async with db.begin_nested():
        await db.scalar(select(Period).where(Period.id==period_id,Period.school_id==sid).with_for_update())
        current=await state(db,sid,year,period_id)
        if not current['editable']:raise Error('tl_no_home_plan')
        if stamp!=current['stamp']:raise Error('group_stale')
        allowed={t.id for t in current['teachers']}
        if set(selections)!={r['norm'].id for r in current['rows']}or any(v and v not in allowed for v in selections.values()):raise Error('tl_teacher_invalid')
        old={a.version_line_id:a for a in current['assignments']};now=datetime.now(timezone.utc);created=[]
        for nid,staff_id in selections.items():
            previous=old.get(nid)
            if previous and previous.staff_member_id==staff_id:continue
            if previous:previous.is_active=False;previous.unassigned_at=now
            if staff_id:created.append(Assignment(school_id=sid,period_id=period_id,version_line_id=nid,staff_member_id=staff_id,assigned_by=uid,assigned_at=now,is_active=True))
        await db.flush();db.add_all(created);await db.flush();return len(created)
