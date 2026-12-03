"""School-owned courses, always checked under the parent plan/class lock."""
import re
from decimal import Decimal
from sqlalchemy import select
from app.modules.education.models_study_plans import SchoolStudyPlanCourse as Course,SchoolStudyPlanLine as Allocation
from app.modules.education.helpers.study_plan_policy import StudyPlanError as Error,amount

async def grouped(db,plan_id):
    result={}
    for c in(await db.scalars(select(Course).join(Allocation,Allocation.id==Course.plan_line_id).where(Allocation.plan_id==plan_id).order_by(Course.id))).all():
        result.setdefault(c.plan_line_id,[]).append(c)
    return result

def prepare(rows,norms,data,existing,values):
    allocations={r.id:r for r in rows};norms={n.id:n for n in norms};markers=set();fields={}
    for key in data:
        if key.startswith('courses_'):
            tail=key[8:]
            if not tail.isdigit()or int(tail)not in allocations or str(data[key])!='1':raise Error('fields')
            markers.add(int(tail))
        elif key.startswith('course_')and not key.startswith('course_name_'):
            m=re.fullmatch(r'course_(\d+)_([cn][1-9]\d{0,9})_(name|weekly)',key)
            if not m:raise Error('fields')
            aid=int(m[1]);fields.setdefault(aid,{}).setdefault(m[2],{})[m[3]]=data[key]
    if set(fields)-markers:raise Error('fields')
    prepared={}
    for aid in markers:
        norm=norms[allocations[aid].version_line_id]
        if norm.component!='variable':raise Error('fields')
        old={c.id:c for c in existing.get(aid,[])};chosen=[]
        if len(fields.get(aid,{}))>100:raise Error('fields')
        for token,parts in fields.get(aid,{}).items():
            if set(parts)!={'name','weekly'}:raise Error('fields')
            name=str(parts['name']).strip();w=amount(parts['weekly'],80)
            if not name or len(name)>255:raise Error('fields')
            # Keep the normative ratio exactly; do not silently round.
            annual=w*norm.annual/norm.weekly
            a=amount(annual)
            if w*norm.annual!=a*norm.weekly:raise Error('ratio')
            previous=old.get(int(token[1:]))if token[0]=='c'else None
            if token[0]=='c'and previous is None:raise Error('fields')
            chosen.append((previous,name,w,a))
        values[norm.id]=(sum((c[2]for c in chosen),Decimal(0)),sum((c[3]for c in chosen),Decimal(0)))
        prepared[aid]=chosen
    # Old clients cannot overwrite a course total without the course list.
    for aid,courses in existing.items():
        if aid not in markers:
            expected=(sum((c.weekly for c in courses),Decimal(0)),sum((c.annual for c in courses),Decimal(0)))
            if values[allocations[aid].version_line_id]!=expected:raise Error('stale')
    return prepared

async def apply(db,rows,prepared,existing):
    for row in rows:
        if row.id not in prepared:continue
        kept=set()
        for previous,name,w,a in prepared[row.id]:
            if previous is None:db.add(Course(plan_line_id=row.id,name=name,weekly=w,annual=a))
            else:
                previous.name=name;previous.weekly=w;previous.annual=a;kept.add(previous.id)
        for old in existing.get(row.id,[]):
            if old.id not in kept:await db.delete(old)
        row.course_name=None
