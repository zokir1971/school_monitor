from datetime import date,datetime,timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from sqlalchemy import select,func
from app.modules.education.models import SchoolStudent as Student,SchoolStudentEnrollment as Enrollment,SchoolClass
from app.modules.education.models_study_plans import CurriculumVersion as Version,CurriculumVersionLine as Norm
from app.modules.education.models_home_education import HomeEducation as Period,HomeStudyPlan as Plan,HomeStudyPlanLine as Line
from app.modules.education.services.study_plan_service import integer
from app.modules.education.helpers.study_plan_policy import StudyPlanError as Error,amount
from app.modules.education.services.school_plan_batch import snapshot_digest
from app.modules.education.repositories.school_scope_repo import SchoolScopeRepo

async def school_lock(db,sid):
    if db.bind.dialect.name=='postgresql':await SchoolScopeRepo.lock_import(db,school_id=sid)

def parse_date(value):
    try:return date.fromisoformat(str(value))
    except (ValueError,TypeError):raise Error('home_dates')from None

async def create_period(db,sid,year,uid,data):
    await school_lock(db,sid)
    student_id=integer(data.get('student_id'));cid=integer(data.get('class_id'))
    student=await db.scalar(select(Student).where(Student.id==student_id,Student.school_id==sid,Student.is_active.is_(True)).with_for_update())
    c=await db.scalar(select(SchoolClass).join(Enrollment,(Enrollment.school_class_id==SchoolClass.id)&(Enrollment.school_id==SchoolClass.school_id)).where(SchoolClass.id==cid,SchoolClass.school_id==sid,SchoolClass.academic_year_start==year,SchoolClass.is_active.is_(True),Enrollment.student_id==student_id,Enrollment.is_active.is_(True)))
    if not student or not c:raise Error('context')
    start=parse_date(data.get('starts_on'));end=parse_date(data.get('ends_on'))
    if start>end or start.year not in {year,year+1}or end.year not in {year,year+1}:raise Error('home_dates')
    if await db.scalar(select(Period.id).where(Period.school_id==sid,Period.student_id==student_id,Period.is_cancelled.is_(False),Period.starts_on<=end,Period.ends_on>=start).limit(1)):raise Error('home_overlap')
    language=str(data.get('language',''));profile=str(data.get('profile','general'));basis=str(data.get('basis','')).strip()
    if language not in {'kz','ru','uz','ug','tg'}or profile not in {'general','special','mild','moderate'}or not basis or len(basis)>500:raise Error('fields')
    if data.get('confirmed')!='yes':raise Error('confirm')
    period=Period(school_id=sid,student_id=student_id,school_class_id=cid,academic_year_start=year,language=language,profile=profile,track=c.education_track or'',starts_on=start,ends_on=end,original_ends_on=end,basis=basis,created_by=uid)
    db.add(period);await db.flush();return period.id


def matches(v,p,c):
    return v.delivery=='home'and v.status=='published'and v.home_profile==p.profile and v.language==p.language and v.grade==c.grade_level and v.track==p.track and v.year_from<=p.academic_year_start<=v.year_to

async def context(db,sid,year,period_id,version_id=None,plan_id=None,lock=False):
    q=select(Period).where(Period.id==period_id,Period.school_id==sid,Period.academic_year_start==year)
    p=await db.scalar(q.with_for_update().execution_options(populate_existing=True)if lock else q)
    if not p:raise Error('missing')
    student=await db.scalar(select(Student).where(Student.id==p.student_id,Student.school_id==sid))
    c=await db.scalar(select(SchoolClass).where(SchoolClass.id==p.school_class_id,SchoolClass.school_id==sid,SchoolClass.academic_year_start==year))
    if not student or not c:raise Error('context')
    enrolled=await db.scalar(select(Enrollment.id).where(Enrollment.school_id==sid,Enrollment.school_class_id==c.id,Enrollment.student_id==student.id,Enrollment.is_active.is_(True)).limit(1))
    plans=list((await db.scalars(select(Plan).where(Plan.period_id==p.id,Plan.school_id==sid).order_by(Plan.revision.desc()))).all())
    current=next((r for r in plans if r.status=='draft'),None)or next((r for r in plans if r.status=='approved'),None)
    selected=next((r for r in plans if r.id==plan_id),None)if plan_id else current
    if plan_id and not selected:raise Error('missing')
    versions=list((await db.scalars(select(Version).where(Version.delivery=='home',Version.status=='published').order_by(Version.id.desc()))).all())
    candidates=[v for v in versions if matches(v,p,c)]if not p.is_cancelled else[]
    vid=version_id or(selected.version_id if selected else None)
    version=next((v for v in versions if v.id==vid and matches(v,p,c)),None)if vid else None
    if vid and not version:raise Error('context')
    norms=list((await db.scalars(select(Norm).where(Norm.version_id==vid).order_by(Norm.id))).all())if version else[]
    rows=list((await db.scalars(select(Line).where(Line.plan_id==selected.id).order_by(Line.id))).all())if selected else[]
    values={r.version_line_id:NS(id=r.version_line_id,weekly=r.weekly,annual=r.annual,course_name=r.course_name)for r in rows}
    rows=[values.get(n.id,NS(id=n.id,weekly=n.weekly if n.component=='invariant'else Decimal(0),annual=n.annual if n.component=='invariant'else Decimal(0),course_name=None))for n in norms]
    stamp=snapshot_digest(dict(period={col.name:getattr(p,col.name)for col in Period.__table__.columns},student_active=student.is_active,class_active=c.is_active,enrolled=bool(enrolled),class_context=[c.grade_level,c.instruction_language,c.education_track],version={col.name:getattr(version,col.name)for col in Version.__table__.columns}if version else None,norms=[{col.name:getattr(n,col.name)for col in Norm.__table__.columns}for n in norms],plans=[{col.name:getattr(r,col.name)for col in Plan.__table__.columns}for r in plans],rows=[dict(id=r.id,weekly=r.weekly,annual=r.annual,course_name=r.course_name)for r in rows]))
    return NS(period=p,student=student,school_class=c,enrolled=bool(enrolled),plans=plans,current=current,selected=selected,version=version,candidates=candidates,norms=norms,rows=rows,stamp=stamp,period_stamp=snapshot_digest({col.name:getattr(p,col.name)for col in Period.__table__.columns}),editable=not p.is_cancelled and not plan_id and bool(enrolled)and c.is_active and student.is_active)


def validate(ctx,data,approve):
    v=ctx.version
    if not v or not ctx.norms:raise Error('home_choose')
    fields={f'{prefix}_{n.id}'for n in ctx.norms for prefix in ['weekly','annual']}
    if {k for k in data if k.startswith(('weekly_','annual_'))}!=fields:raise Error('stale')
    if {k for k in data if k.startswith('name_')}-{f'name_{n.id}'for n in ctx.norms if n.component=='variable'}:raise Error('fields')
    desired={};changed_fixed=False;weekly=Decimal(0);annual=Decimal(0);vw=Decimal(0);va=Decimal(0)
    for n in ctx.norms:
        w=amount(data[f'weekly_{n.id}'],80);a=amount(data[f'annual_{n.id}'])
        if w*n.annual!=a*n.weekly:raise Error('ratio')
        if n.component=='invariant':
            if (w,a)!=(n.weekly,n.annual):
                if not v.home_flex or not w:raise Error('invariant')
                changed_fixed=True
            weekly+=w;annual+=a
        else:
            if w>n.weekly or a>n.annual:raise Error('limits')
            vw+=w;va+=a
        name=str(data.get(f'name_{n.id}','')).strip()or None
        if name and(len(name)>255 or n.component!='variable'):raise Error('fields')
        desired[n.id]=(w,a,name)
    fixed=[n for n in ctx.norms if n.component=='invariant']
    if weekly!=sum((n.weekly for n in fixed),Decimal(0))or annual!=sum((n.annual for n in fixed),Decimal(0)):raise Error('totals')
    if vw>v.variable_weekly or va>v.variable_annual or(approve and(vw!=v.variable_weekly or va!=v.variable_annual)):raise Error('budget')
    basis=str(data.get('redistribution_basis','')).strip()
    if len(basis)>1000 or(changed_fixed and not basis):raise Error('home_redistribution_basis')
    return desired,basis

async def save(db,sid,year,period_id,vid,uid,data,approve):
    await school_lock(db,sid)
    async with db.begin_nested():
        ctx=await context(db,sid,year,period_id,vid,lock=True)
        if not ctx.editable:raise Error('context')
        if str(data.get('snapshot',''))!=ctx.stamp:raise Error('group_stale')
        if data.get('confirmed')!='yes':raise Error('confirm')
        if any(p.version_id!=vid for p in ctx.plans if p.status in {'draft','approved'}):raise Error('school_tup_locked')
        desired,basis=validate(ctx,data,approve)
        current=ctx.current
        identical=current and desired=={r.id:(r.weekly,r.annual,r.course_name)for r in ctx.rows}and basis==current.redistribution_basis
        if identical and(current.status=='approved'or not approve):return current.id,False
        if current and current.status=='draft':plan=current
        else:
            plan=Plan(school_id=sid,period_id=period_id,version_id=vid,revision=max((p.revision for p in ctx.plans),default=0)+1,created_by=uid);db.add(plan);await db.flush()
        existing={r.version_line_id:r for r in(await db.scalars(select(Line).where(Line.plan_id==plan.id))).all()}
        for nid,(w,a,name)in desired.items():
            row=existing.get(nid)
            if row is None:row=Line(plan_id=plan.id,version_id=vid,version_line_id=nid);db.add(row)
            row.weekly=w;row.annual=a;row.course_name=name
        plan.redistribution_basis=basis
        if approve:
            for old in ctx.plans:
                if old.id!=plan.id and old.status=='approved':old.status='superseded'
            await db.flush();plan.status='approved';plan.approved_by=uid;plan.approved_at=datetime.now(timezone.utc)
        await db.flush();return plan.id,True


async def change_period(db,sid,year,period_id,uid,data,cancel=False):
    await school_lock(db,sid)
    period=await db.scalar(select(Period).where(Period.school_id==sid,Period.academic_year_start==year,Period.id==period_id).with_for_update().execution_options(populate_existing=True))
    if not period:raise Error('missing')
    stamp=snapshot_digest({col.name:getattr(period,col.name)for col in Period.__table__.columns})
    if str(data.get('period_snapshot',''))!=stamp:raise Error('group_stale')
    basis=str(data.get('change_basis','')).strip()
    if not basis or len(basis)>500 or data.get('confirmed')!='yes':raise Error('confirm')
    if period.is_cancelled:raise Error('frozen')
    if cancel:
        if await db.scalar(select(Plan.id).where(Plan.period_id==period.id,Plan.school_id==sid,Plan.approved_at.is_not(None)).limit(1)):raise Error('home_cancel_used')
        period.is_cancelled=True
    else:
        end=parse_date(data.get('ends_on'))
        if not period.starts_on<=end<=period.ends_on:raise Error('home_dates')
        period.ends_on=end
    period.change_basis=basis;period.changed_by=uid;period.changed_at=datetime.now(timezone.utc)
    await db.flush()
