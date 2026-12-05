"""School-owned subject membership. No normative rule writes or teacher reassignment."""
import hashlib,json
from uuid import uuid4
from datetime import datetime,timezone
from sqlalchemy import select
from sqlalchemy.orm import raiseload
from app.modules.reviews.models_task_review import SchoolMethodAssociation as Association
from app.modules.schools.models_method_subjects import SchoolMethodSubject as Link
from app.modules.schools.method_association_repo import SchoolMethodAssociationRepository as Repo
from app.modules.education.models import Subject

class SchoolMOError(ValueError):pass

def key(value):return ' '.join(str(value or '').split()).casefold()
def version(items,links):
    data=[sorted((i.id,i.code,i.name,i.is_active,str(i.updated_at))for i in items),sorted((l.id,l.association_id,l.subject_id,l.is_active)for l in links)]
    return hashlib.sha256(json.dumps(data,ensure_ascii=False).encode()).hexdigest()

async def state(db,school_id,refresh=False):
    items=await Repo.get_all_by_school(db,school_id=school_id,refresh=refresh)
    links=list((await db.scalars(select(Link).where(Link.school_id==school_id).execution_options(populate_existing=refresh))).all())
    return items,links

async def page(db,school_id):
    items,links=await state(db,school_id)
    owned={i.id:i for i in items}
    from app.modules.education.services.subject_options import school_subjects,current_year
    subjects=await school_subjects(db,school_id,current_year(),preserve_ids={l.subject_id for l in links if l.is_active})
    mapping={l.subject_id:l.association_id for l in links if l.is_active and l.association_id in owned and owned[l.association_id].is_active}
    rows=[dict(item=i,subjects=[s.id for s in subjects if mapping.get(s.id)==i.id])for i in items]
    return dict(rows=rows,subjects=subjects,version=version(items,links),unassigned=[s for s in subjects if s.is_active and s.id not in mapping],mapping=mapping)

async def save(db,school_id,user_id,action,association_id,name,active,subject_ids,expected):
    if not await Repo.lock_school(db,school_id=school_id):raise SchoolMOError('invalid')
    items,links=await state(db,school_id,True)
    if version(items,links)!=expected:raise SchoolMOError('stale')
    name=' '.join(str(name or '').split())
    if not name or len(name)>200 or action not in ('create','save'):raise SchoolMOError('invalid')
    item=next((i for i in items if i.id==association_id),None)if association_id else None
    if action=='save'and not item:raise SchoolMOError('invalid')
    if any(key(i.name)==key(name)and i is not item for i in items):raise SchoolMOError('duplicate')
    ids=set(subject_ids)
    subjects={s.id:s for s in(await db.scalars(select(Subject).where(Subject.id.in_(ids)))).all()}
    old={l.subject_id:l for l in links if l.is_active and item and l.association_id==item.id}
    if set(subjects)!=ids or any(not s.is_active and s.id not in old for s in subjects.values()):raise SchoolMOError('invalid')
    from app.modules.education.services.subject_options import school_subjects,current_year
    allowed={s.id for s in await school_subjects(db,school_id,current_year())}|set(old)
    if not ids<=allowed:raise SchoolMOError('invalid')
    owned={i.id:i for i in items}
    if active and any(l.subject_id in ids and l.is_active and(not item or l.association_id!=item.id)and owned.get(l.association_id)and owned[l.association_id].is_active for l in links):raise SchoolMOError('occupied')
    if action=='create':
        item=Association(school_id=school_id,code='school_'+uuid4().hex,name=name,is_active=active);db.add(item);await db.flush()
    item.name=name;item.is_active=active
    now=datetime.now(timezone.utc)
    # Inactive MOs release their subjects; closed links remain in history.
    if not active:ids=set()
    for l in links:
        if l.is_active and (l.association_id==item.id and l.subject_id not in ids or active and l.subject_id in ids and l.association_id!=item.id):l.is_active=False;l.ended_at=now
    await db.flush()
    for sid in ids:
        if sid not in old:db.add(Link(school_id=school_id,subject_id=sid,association_id=item.id,is_active=True,assigned_by=user_id,assigned_at=now))
    await db.flush()

async def subject_associations(db,school_id):
    records=(await db.execute(select(Link.subject_id,Association).join(Association,(Association.id==Link.association_id)&(Association.school_id==Link.school_id)).where(Link.school_id==school_id,Link.is_active.is_(True),Association.is_active.is_(True)).options(raiseload('*')))).all()
    return {sid:item for sid,item in records}
