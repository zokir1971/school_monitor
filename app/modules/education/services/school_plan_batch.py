"""One editor for compatible classes; approved history is changed only on an explicit save."""
from collections import defaultdict
from datetime import datetime,timezone,date
from decimal import Decimal
from types import SimpleNamespace as NS
from sqlalchemy import select
from app.modules.education.models import SchoolClass
from app.modules.education.models_study_plans import CurriculumVersion as Version,SchoolStudyPlan as Plan,SchoolStudyPlanLine as Allocation,SchoolStudyPlanCourse as Course
from app.modules.education.repositories.study_plan_repo import StudyPlanRepo as Repo
from app.modules.education.services.study_plan_service import StudyPlanService as Plans,integer
from app.modules.education.helpers.study_plan_policy import StudyPlanError as Error,applicable,validate_allocations,amount
from app.modules.education.helpers.curriculum_package import digest
from app.modules.education.services import study_plan_courses as Courses


def snapshot_digest(value):
    def plain(v):
        if isinstance(v,datetime):return v.replace(tzinfo=v.tzinfo or timezone.utc).astimezone(timezone.utc).isoformat()
        if isinstance(v,date):return v.isoformat()
        if isinstance(v,dict):return {k:plain(item)for k,item in v.items()}
        if isinstance(v,list):return [plain(item)for item in v]
        return v
    return digest(plain(value))


def class_ids(value):
    parts=str(value).split(',')
    if not 1<=len(parts)<=200:raise Error('group_empty')
    ids=[integer(p)for p in parts]
    if len(set(ids))!=len(ids):raise Error('fields')
    return sorted(ids)


def groups(classes,candidates,plans,versions):
    byclass=defaultdict(list)
    for p in plans:byclass[p.class_id].append(p)
    result={}
    for c in classes:
        history=byclass[c.id]
        approved=next((p for p in history if p.status=='approved'),None)
        draft=next((p for p in history if p.status=='draft'),None)
        current=draft or approved
        options=[v for v in candidates[c.id]if not current or v.id==current.version_id]
        # A published version used by an approved plan may be older than the newest family revision.
        if current and not any(v.id==current.version_id for v in options):
            own=versions.get(current.version_id)
            if own and applicable(own,c):options.append(own)
        key=(c.grade_level,c.instruction_language,c.education_track or '',current.version_id if current else options[0].id if len(options)==1 else None,tuple(v.id for v in options))
        group=result.setdefault(key,dict(grade=c.grade_level,language=c.instruction_language,track=c.education_track or '',options=options,classes=[]))
        group['classes'].append(dict(item=c,current=current,history=[p for p in history if not current or p.id!=current.id]))
    return list(result.values())


async def context(db,sid,year,vid,ids,lock=False):
    if not ids or len(ids)>200 or len(set(ids))!=len(ids):raise Error('group_empty')
    ids=sorted(integer(i)for i in ids)
    q=select(SchoolClass).where(SchoolClass.school_id==sid,SchoolClass.academic_year_start==year,SchoolClass.is_active.is_(True),SchoolClass.id.in_(ids)).order_by(SchoolClass.id)
    if lock:q=q.with_for_update().execution_options(populate_existing=True)
    classes=list((await db.scalars(q)).all())
    if len(classes)!=len(ids):raise Error('context')
    version=await Repo.version(db,vid,lock)
    if not version or any(not applicable(version,c)for c in classes):raise Error('context')
    plans=sorted(await Repo.plans(db,sid,ids),key=lambda p:(p.class_id,-p.revision,p.id))
    if any(p.status in {'draft','approved'}and p.version_id!=vid for p in plans):raise Error('school_tup_locked')
    norms=await Repo.norms(db,vid)
    rows=list((await db.scalars(select(Allocation).where(Allocation.plan_id.in_([p.id for p in plans])).order_by(Allocation.id))).all())if plans else[]
    courses=list((await db.scalars(select(Course).where(Course.plan_line_id.in_([r.id for r in rows])).order_by(Course.id))).all())if rows else[]
    byclass=defaultdict(list);byplan=defaultdict(list);byrow=defaultdict(list)
    for p in plans:byclass[p.class_id].append(p)
    for row in rows:byplan[row.plan_id].append(row)
    for course in courses:byrow[course.plan_line_id].append(course)
    current={c.id:next((p for p in byclass[c.id]if p.status=='draft'),None)or next((p for p in byclass[c.id]if p.status=='approved'),None)for c in classes}
    stamp=snapshot_digest(dict(school=sid,year=year,version={col.name:getattr(version,col.name)for col in Version.__table__.columns},classes=[{k:getattr(c,k)for k in ['id','grade_level','instruction_language','education_track','is_active','academic_year_start']}for c in classes],plans=[{col.name:getattr(p,col.name)for col in Plan.__table__.columns}for p in plans],norms=[{col.name:getattr(n,col.name)for col in n.__table__.columns}for n in norms],rows=[{col.name:getattr(r,col.name)for col in Allocation.__table__.columns}for r in rows],courses=[{col.name:getattr(c,col.name)for col in Course.__table__.columns}for c in courses]))
    return NS(classes=classes,version=version,norms=norms,plans=plans,byclass=byclass,byplan=byplan,byrow=byrow,current=current,stamp=stamp)


def values_for(ctx,plan):
    allocations={r.version_line_id:r for r in ctx.byplan[plan.id]}if plan else{}
    return {n.id:dict(weekly=allocations[n.id].weekly if n.id in allocations else n.weekly if n.component=='invariant'else Decimal(0),annual=allocations[n.id].annual if n.id in allocations else n.annual if n.component=='invariant'else Decimal(0),course_name=allocations[n.id].course_name if n.id in allocations else None,courses=[dict(id=c.id,name=c.name,weekly=c.weekly,annual=c.annual)for c in ctx.byrow[allocations[n.id].id]]if n.id in allocations else[])for n in ctx.norms}


def editor(ctx):
    # Existing settings are used as a template; GET never creates a draft/revision.
    source=next((ctx.current[c.id]for c in ctx.classes if ctx.current[c.id]),None)
    values=values_for(ctx,source)
    rows=[NS(id=n.id,version_line_id=n.id,**{k:values[n.id][k]for k in ['weekly','annual','course_name']})for n in ctx.norms]
    courses={n.id:[NS(**c)for c in values[n.id]['courses']]for n in ctx.norms if values[n.id]['courses']}
    fingerprints={digest({nid:{k:v for k,v in row.items()if k!='courses'}|{'courses':[{k:v for k,v in c.items()if k!='id'}for c in row['courses']]}for nid,row in values_for(ctx,ctx.current[cls.id]).items()})for cls in ctx.classes}
    return dict(rows=rows,courses=courses,mixed=len(fingerprints)>1,source_class=next((c for c in ctx.classes if source and c.id==source.class_id),ctx.classes[0]))


def prepared_values(ctx,data):
    form_rows=editor(ctx);rows=form_rows['rows']
    expected={f'{prefix}_{n.id}'for n in ctx.norms for prefix in ['weekly','annual']}
    if {k for k in data if k.startswith(('weekly_','annual_'))}!=expected:raise Error('stale')
    values={n.id:(amount(data[f'weekly_{n.id}'],80),amount(data[f'annual_{n.id}']))for n in ctx.norms}
    prepared=Courses.prepare(rows,ctx.norms,data,form_rows['courses'],values)
    allowed={f'course_name_{n.id}'for n in ctx.norms if n.component=='variable'}
    if {k for k in data if k.startswith('course_name_')}-allowed:raise Error('fields')
    desired={}
    for n in ctx.norms:
        source=form_rows['courses'].get(n.id,[])
        chosen=prepared.get(n.id)
        # Course lists not explicitly posted remain the source template's list.
        courses=[dict(name=name,weekly=w,annual=a,old_name=old.name if old else None)for old,name,w,a in chosen]if chosen is not None else[dict(name=c.name,weekly=c.weekly,annual=c.annual,old_name=c.name)for c in source]
        name=str(data.get(f'course_name_{n.id}',next(r.course_name for r in rows if r.id==n.id)or'')).strip()or None
        if name and len(name)>255:raise Error('fields')
        desired[n.id]=dict(weekly=values[n.id][0],annual=values[n.id][1],course_name=None if courses or chosen is not None else name,courses=courses)
    return desired,values


def same(current,desired):
    def signature(values):
        return digest({nid:dict(weekly=r['weekly'],annual=r['annual'],course_name=r['course_name'],courses=[{k:c[k]for k in ['name','weekly','annual']}for c in r['courses']])for nid,r in values.items()})
    return signature(current)==signature(desired)


async def save(db,sid,year,vid,ids,uid,data,approve=False):
    from app.modules.education.repositories.school_scope_repo import SchoolScopeRepo
    if db.bind.dialect.name=='postgresql':await SchoolScopeRepo.lock_import(db,school_id=sid)
    async with db.begin_nested():
        ctx=await context(db,sid,year,vid,ids,lock=True)
        if str(data.get('snapshot',''))!=ctx.stamp:raise Error('group_stale')
        if data.get('confirmed')!='yes':raise Error('confirm_kind')
        desired,values=prepared_values(ctx,data)
        validate_allocations(ctx.version,ctx.norms,values,complete=approve)
        result=dict(changed=0,unchanged=0)
        for cls in ctx.classes:
            current=ctx.current[cls.id]
            approved=next((p for p in ctx.byclass[cls.id]if p.status=='approved'),None)
            if approve and approved and same(values_for(ctx,approved),desired):
                if current and current.status=='draft':current.status='superseded';result['changed']+=1
                else:result['unchanged']+=1
                continue
            if current and same(values_for(ctx,current),desired)and(current.status=='approved'or not approve):
                result['unchanged']+=1;continue
            if current and current.status=='draft':pid=current.id
            else:pid=await Plans.create_plan(db,sid,cls.id,vid,uid,True)
            rows=await Repo.allocations(db,pid);existing=await Courses.grouped(db,pid);payload={}
            for row in rows:
                wanted=desired[row.version_line_id]
                payload[f'weekly_{row.id}']=str(wanted['weekly']);payload[f'annual_{row.id}']=str(wanted['annual'])
                if wanted['courses']or existing.get(row.id):
                    payload[f'courses_{row.id}']='1';used=set()
                    for index,course in enumerate(wanted['courses'],1):
                        old=next((c for c in existing.get(row.id,[])if c.id not in used and c.name==(course['old_name']or course['name'])),None)
                        if old:used.add(old.id)
                        token='c'+str(old.id)if old else'n'+str(index)
                        payload[f'course_{row.id}_{token}_name']=course['name'];payload[f'course_{row.id}_{token}_weekly']=str(course['weekly'])
                elif next(n for n in ctx.norms if n.id==row.version_line_id).component=='variable':payload[f'course_name_{row.id}']=wanted['course_name']or''
            await Plans.save_plan(db,sid,pid,uid,payload,approve)
            result['changed']+=1
        await db.flush()
    return result


def restore_editor(ctx,data):
    """Keep submitted hours/course names visible after validation errors; never persist them."""
    import re
    view=editor(ctx)
    markers={int(k[8:])for k in data if re.fullmatch(r'courses_[1-9]\d*',k)and data[k]=='1'}
    for row in view['rows']:
        row.weekly=str(data.get(f'weekly_{row.id}',row.weekly));row.annual=str(data.get(f'annual_{row.id}',row.annual))
        if row.id not in markers:continue
        norm=next(n for n in ctx.norms if n.id==row.id)
        if norm.component!='variable':continue
        names={}
        for key in data:
            match=re.fullmatch(r'course_'+str(row.id)+r'_([cn][1-9]\d{0,9})_(name|weekly)',key)
            if match:names.setdefault(match[1],{})[match[2]]=str(data[key])
        courses=[]
        for token,parts in names.items():
            w=parts.get('weekly','')
            try:annual=amount(amount(w,80)*norm.annual/norm.weekly)
            except Error:annual='—'
            courses.append(NS(id=int(token[1:]),token=token,name=parts.get('name',''),weekly=w,annual=annual))
        view['courses'][row.id]=courses
    view['course_markers']=markers
    return view


def display_totals(rows):
    result={}
    for key in ['weekly','annual']:
        try:result[key]=sum((amount(getattr(r,key))for r in rows),Decimal(0))
        except Error:result[key]='—'
    return result
