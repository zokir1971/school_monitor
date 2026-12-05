from datetime import datetime,timezone
from decimal import Decimal
import re
from urllib.parse import urlsplit
from sqlalchemy import select
from app.modules.education.helpers.study_plan_policy import StudyPlanError as Error,amount,applicable,validate_allocations
from app.modules.education.repositories.study_plan_repo import StudyPlanRepo as Repo
from app.modules.education.models_study_plans import CurriculumVersion as Version,CurriculumVersionLine as Norm,SchoolStudyPlan as Plan,SchoolStudyPlanLine as Allocation
from app.modules.education.models import Subject


def integer(value,lo=1,hi=2147483647):
    try:
        n=int(str(value))
        if not lo<=n<=hi:raise ValueError()
        return n
    except (ValueError,TypeError):raise Error('fields')from None

def text(data,key,limit,required=True):
    value=str(data.get(key,'')).strip()
    if len(value)>limit or (required and not value):raise Error('fields')
    return value

class StudyPlanService:
    @staticmethod
    async def editable(db,vid):
        v=await Repo.version(db,vid,True)
        if not v:raise Error('missing')
        if v.status!='draft':raise Error('frozen')
        return v

    @staticmethod
    def header(data):
        result={k:text(data,k,n)for k,n in [('title_ru',255),('title_kk',255),('legal_reference',500),('source_url',1000),('appendix',120),('school_kind',120)]}
        try:url=urlsplit(result['source_url'])
        except ValueError:raise Error('fields')from None
        if url.scheme not in {'http','https'}or not url.netloc or url.username or url.password:raise Error('fields')
        result.update(language=str(data.get('language','')),grade=integer(data.get('grade'),1,12),track=str(data.get('track','')),
            year_from=integer(data.get('year_from'),2000,2100),year_to=integer(data.get('year_to'),2000,2100),
            variable_weekly=amount(data.get('variable_weekly','0'),80),variable_annual=amount(data.get('variable_annual','0')),
            total_weekly=amount(data.get('total_weekly','0'),80),total_annual=amount(data.get('total_annual','0')),
            notes_ru=text(data,'notes_ru',10000,False),notes_kk=text(data,'notes_kk',10000,False))
        result.update(delivery=str(data.get('delivery','classroom')),home_profile=str(data.get('home_profile','')),home_flex=str(data.get('home_flex','')).lower()in {'true','yes','1'})
        if result['delivery']not in {'classroom','home'}or(result['delivery']=='classroom'and(result['home_profile']or result['home_flex']))or(result['delivery']=='home'and result['home_profile']not in {'general','special','mild','moderate'}):raise Error('fields')
        if result['language']not in {'kz','ru','uz','ug','tg'}or result['year_to']<result['year_from']:raise Error('fields')
        if result['track']and(result['track']not in {'emn','ogn'}or result['grade']not in {10,11}):raise Error('fields')
        if result['total_weekly']<result['variable_weekly']or result['total_annual']<result['variable_annual']:raise Error('totals')
        if bool(result['variable_weekly'])!=bool(result['variable_annual']):raise Error('hours')
        return result

    @classmethod
    async def create_version(cls,db,user_id,data):
        code=text(data,'code',80)
        if not re.fullmatch('[a-zA-Z0-9_-]+',code):raise Error('fields')
        if await db.scalar(select(Version.id).where(Version.code==code).limit(1)):raise Error('duplicate')
        v=Version(code=code,revision=1,created_by=user_id,**cls.header(data));db.add(v);await db.flush();return v.id

    @classmethod
    async def save_header(cls,db,vid,data):
        v=await cls.editable(db,vid)
        values=cls.header(data)
        for k,value in values.items():setattr(v,k,value)
        await db.flush()

    @classmethod
    async def save_line(cls,db,vid,data):
        await cls.editable(db,vid)
        norms=await Repo.norms(db,vid)
        line_id=integer(data.get('line_id','0'),0)
        subject_id=integer(data.get('subject_id'))
        subject=await db.scalar(select(Subject).where(Subject.id==subject_id,Subject.is_active.is_(True)))
        if not subject:raise Error('fields')
        row=next((n for n in norms if n.id==line_id),None)if line_id else None
        if line_id and row is None:raise Error('missing')
        if any(n.subject_id==subject_id and n.component==str(data.get('component',''))and n is not row for n in norms):raise Error('duplicate')
        values=dict(subject_id=subject_id,name_ru=text(data,'name_ru',255),name_kk=text(data,'name_kk',255),
            component=str(data.get('component','')),weekly=amount(data.get('weekly'),80),annual=amount(data.get('annual')),
            split_policy=text(data,'split_policy',500,False))
        if values['component']not in {'invariant','variable'}or not values['weekly']or not values['annual']:raise Error('hours')
        if row is None:row=Norm(version_id=vid,**values);db.add(row)
        else:
            for k,value in values.items():setattr(row,k,value)
        await db.flush()

    @classmethod
    async def delete_line(cls,db,vid,line_id):
        await cls.editable(db,vid)
        row=next((r for r in await Repo.norms(db,vid)if r.id==line_id),None)
        if not row:raise Error('missing')
        await db.delete(row);await db.flush()

    @classmethod
    async def publish(cls,db,vid,user_id,confirmed):
        await cls.publish_batch(db,[vid],user_id,confirmed)

    @classmethod
    async def publish_batch(cls,db,version_ids,user_id,confirmed):
        ids=sorted({integer(value) for value in version_ids})
        if not ids or len(ids)>200:raise Error('publish_selection')
        if not confirmed:raise Error('confirm')
        from app.modules.education.services.version_curriculum_rules import ensure,reference_lock
        # Same advisory/row lock order for single and batch publication.
        await reference_lock(db)
        async with db.begin_nested():
            versions=list((await db.scalars(select(Version).where(Version.id.in_(ids))
                .order_by(Version.id).with_for_update().execution_options(populate_existing=True))).all())
            if len(versions)!=len(ids):raise Error('missing')
            grouped={vid:[] for vid in ids}
            for row in (await db.scalars(select(Norm).where(Norm.version_id.in_(ids)).order_by(Norm.id))).all():
                grouped[row.version_id].append(row)
            # Check every selected draft before freezing any of them.
            for version in versions:
                if version.status!='draft':raise Error('frozen')
                cls.validate_publication(version,grouped[version.id],True)
            now=datetime.now(timezone.utc)
            for version in versions:
                version.status='published';version.published_by=user_id;version.published_at=now
            await db.flush()
            try:await ensure(db,ids)
            except ValueError as exc:raise Error('fields')from exc
        return len(versions)

    @classmethod
    def validate_publication(cls,v,rows,confirmed):
        if not confirmed:raise Error('confirm')
        if not rows or not any(r.component=='invariant'for r in rows):raise Error('empty')
        # Revalidate stored content as well as browser form data before freezing it.
        cls.header({k:getattr(v,k)for k in ['title_ru','title_kk','legal_reference','source_url','appendix','school_kind','language','grade','track','year_from','year_to','variable_weekly','variable_annual','total_weekly','total_annual','notes_ru','notes_kk','delivery','home_profile','home_flex']})
        invariant=[r for r in rows if r.component=='invariant']
        if sum((r.weekly for r in invariant),Decimal(0))+v.variable_weekly!=v.total_weekly or sum((r.annual for r in invariant),Decimal(0))+v.variable_annual!=v.total_annual:raise Error('totals')
        variable=[r for r in rows if r.component=='variable']
        if sum((r.weekly for r in variable),Decimal(0))<v.variable_weekly or sum((r.annual for r in variable),Decimal(0))<v.variable_annual:raise Error('budget')
        for r in rows:
            if not r.name_ru.strip()or not r.name_kk.strip()or r.weekly<=0 or r.annual<=0:raise Error('fields')
            if not v.variable_weekly and r.component=='variable':raise Error('budget')

    @staticmethod
    async def clone(db,vid,user_id):
        source=await Repo.version(db,vid)
        if not source:raise Error('missing')
        # Lock all family revisions in stable order: concurrent clones cannot reuse a number.
        family=list((await db.scalars(select(Version).where(Version.code==source.code).order_by(Version.id).with_for_update().execution_options(populate_existing=True))).all())
        if source.status!='published':raise Error('publish_first')
        keys=['code','title_ru','title_kk','legal_reference','source_url','appendix','school_kind','language','grade','track','year_from','year_to','variable_weekly','variable_annual','total_weekly','total_annual','notes_ru','notes_kk','delivery','home_profile','home_flex']
        v=Version(**{k:getattr(source,k)for k in keys},revision=await Repo.next_revision(db,source.code),created_by=user_id);db.add(v);await db.flush()
        for row in await Repo.norms(db,source.id):
            db.add(Norm(version_id=v.id,**{k:getattr(row,k)for k in ['subject_id','name_ru','name_kk','component','weekly','annual','split_policy']}))
        await db.flush();return v.id

    @staticmethod
    async def create_plan(db,sid,cid,vid,user_id,confirmed):
        from app.modules.education.repositories.school_scope_repo import SchoolScopeRepo
        if db.bind.dialect.name=='postgresql':await SchoolScopeRepo.lock_import(db,school_id=sid)
        c=await Repo.school_class(db,sid,cid,True)
        if not c:raise Error('missing')
        v=await Repo.version(db,vid,True)
        if not v or not applicable(v,c):raise Error('context')
        if not confirmed:raise Error('confirm_kind')
        from app.modules.org.school_classification import effective
        from app.modules.education.services.subject_options import school_kind_code
        profile=(await effective(db,[sid],c.academic_year_start)).get(sid)
        existing=await Repo.class_plans(db,cid)
        retained=any(p.status=='approved' and p.version_id==vid for p in existing)
        if not retained and (not profile or school_kind_code(v.school_kind)!=profile.school_kind):raise Error('context')
        if any(p.status=='approved' and p.version_id!=vid for p in existing):raise Error('school_tup_locked')
        if any(p.status=='draft'for p in existing):raise Error('draft_exists')
        p=Plan(school_id=sid,class_id=cid,version_id=vid,revision=max((p.revision for p in existing),default=0)+1,
            created_by=user_id,school_kind_confirmed=True);db.add(p);await db.flush()
        previous=next((r for r in existing if r.status=='approved'and r.version_id==vid),None)
        old={a.version_line_id:a for a in await Repo.allocations(db,previous.id)}if previous else {}
        from app.modules.education.services.study_plan_courses import grouped
        from app.modules.education.models_study_plans import SchoolStudyPlanCourse as Course
        old_courses=await grouped(db,previous.id)if previous else{}
        course_copies=[]
        for r in await Repo.norms(db,vid):
            w,a=(old[r.id].weekly,old[r.id].annual)if r.id in old else ((r.weekly,r.annual)if r.component=='invariant'else(Decimal(0),Decimal(0)))
            allocation=Allocation(plan_id=p.id,version_id=vid,version_line_id=r.id,weekly=w,annual=a,course_name=old[r.id].course_name if r.id in old else None)
            db.add(allocation)
            course_copies.append((allocation,old_courses.get(old[r.id].id if r.id in old else None,[])))
        await db.flush()
        for allocation,courses in course_copies:
            for course in courses:db.add(Course(plan_line_id=allocation.id,name=course.name,weekly=course.weekly,annual=course.annual,origin_course_id=course.origin_course_id or course.id))
        await db.flush();return p.id

    @staticmethod
    async def revise_variable(db,sid,pid,user_id):
        from app.modules.education.repositories.school_scope_repo import SchoolScopeRepo
        if db.bind.dialect.name=='postgresql':await SchoolScopeRepo.lock_import(db,school_id=sid)
        source=await Repo.plan(db,sid,pid)
        if not source:raise Error('missing')
        c=await Repo.school_class(db,sid,source.class_id,True)
        if not c:raise Error('missing')
        source=await Repo.plan(db,sid,pid,True)
        if source.status!='approved':raise Error('frozen')
        drafts=[p for p in await Repo.class_plans(db,c.id)if p.status=='draft']
        if drafts:
            if drafts[0].version_id!=source.version_id:raise Error('school_tup_locked')
            return drafts[0].id
        return await StudyPlanService.create_plan(db,sid,c.id,source.version_id,user_id,True)

    @staticmethod
    async def save_plan(db,sid,pid,user_id,data,approve=False):
        from app.modules.education.repositories.school_scope_repo import SchoolScopeRepo
        if db.bind.dialect.name=='postgresql':await SchoolScopeRepo.lock_import(db,school_id=sid)
        # Same lock order for create/approve: class, then plan, then normative version.
        found=await Repo.plan(db,sid,pid)
        if not found:raise Error('missing')
        c=await Repo.school_class(db,sid,found.class_id,True)
        p=await Repo.plan(db,sid,pid,True)
        if p.status!='draft':raise Error('frozen')
        if not c:raise Error('context')
        if any(old.status=='approved' and old.version_id!=p.version_id for old in await Repo.class_plans(db,c.id)):raise Error('school_tup_locked')
        v=await Repo.version(db,p.version_id,True)
        if not c or not applicable(v,c):raise Error('context')
        norms=await Repo.norms(db,v.id);rows=await Repo.allocations(db,p.id)
        fields={f'{prefix}_{r.id}'for r in rows for prefix in ['weekly','annual']}
        provided={k for k in data if k.startswith(('weekly_','annual_'))}
        if provided!=fields:raise Error('stale')
        values={r.version_line_id:(amount(data[f'weekly_{r.id}'],80),amount(data[f'annual_{r.id}']))for r in rows}
        from app.modules.education.services.study_plan_courses import grouped,prepare,apply
        existing_courses=await grouped(db,pid)
        prepared=prepare(rows,norms,data,existing_courses,values)
        validate_allocations(v,norms,values,complete=approve)
        by_norm={n.id:n for n in norms}
        allowed_names={f'course_name_{r.id}' for r in rows if by_norm[r.version_line_id].component=='variable'}
        if {k for k in data if k.startswith('course_name_')}-allowed_names:raise Error('fields')
        course_names={r.id:text(data,f'course_name_{r.id}',255,False) or None for r in rows if f'course_name_{r.id}' in data}
        for r in rows:
            r.weekly,r.annual=values[r.version_line_id]
            if r.id in course_names:r.course_name=course_names[r.id]
        await apply(db,rows,prepared,existing_courses)
        if approve:
            if not p.school_kind_confirmed:raise Error('confirm_kind')
            for old in await Repo.class_plans(db,c.id):
                if old.status=='approved':old.status='superseded'
            await db.flush() # release the partial unique approved key before installing the replacement
            p.status='approved';p.approved_by=user_id;p.approved_at=datetime.now(timezone.utc)
        await db.flush()

    @staticmethod
    async def create_class_batch(db,sid,year,user_id,choices,confirmed):
        from app.modules.education.repositories.school_scope_repo import SchoolScopeRepo
        if db.bind.dialect.name=='postgresql':await SchoolScopeRepo.lock_import(db,school_id=sid)
        if not confirmed:raise Error('confirm_kind')
        if not choices or len(choices)>500:raise Error('batch_empty')
        classes={c.id:c for c in await Repo.classes(db,sid,year)}
        if set(choices)-set(classes):raise Error('context')
        created=[]
        async with db.begin_nested():
            for cid,vid in sorted(choices.items()):
                locked=await Repo.school_class(db,sid,cid,True)
                if not locked or locked.academic_year_start!=year:raise Error('context')
                created.append(await StudyPlanService.create_plan(db,sid,cid,vid,user_id,True))
        return created
