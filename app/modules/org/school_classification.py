"""Bulk school metadata; reuse the effective-year profile consumed by TUP grouping."""
import hashlib,json
from datetime import datetime,timezone
from sqlalchemy import select,func,text
from app.modules.org.models import School,District
from app.modules.education.models_study_plans import SchoolGroupingProfile as Profile
from app.modules.education.services.grouping_policy_service import KINDS
from app.modules.education.services.version_curriculum_rules import reference_lock

class ClassificationError(ValueError):pass

def integer(value,low=1,high=2147483647):
    try:n=int(str(value))
    except (ValueError,TypeError):raise ClassificationError('invalid')from None
    if not low<=n<=high:raise ClassificationError('invalid')
    return n

async def effective(db,ids,year):
    if not ids:return {}
    latest=select(Profile.school_id,func.max(Profile.academic_year_start).label('year')).where(Profile.school_id.in_(ids),Profile.academic_year_start<=year).group_by(Profile.school_id).subquery()
    return {p.school_id:p for p in(await db.scalars(select(Profile).join(latest,(latest.c.school_id==Profile.school_id)&(latest.c.year==Profile.academic_year_start)).execution_options(populate_existing=True))).all()}

async def targets(db,data,lock=False):
    district=integer(data.get('district_id'));region=integer(data.get('region_id'))
    valid=await db.scalar(select(District.id).where(District.id==district,District.region_id==region))
    if not valid:raise ClassificationError('district_required')
    query=select(School.id,School.name,School.district_id).where(School.district_id==district).order_by(School.id)
    if lock:query=query.with_for_update()
    if data.get('scope')=='selected':
        ids=data.getlist('profile_ids')if hasattr(data,'getlist')else data.get('profile_ids',[])
        if not isinstance(ids,(list,tuple))or not ids:raise ClassificationError('choose_schools')
        selected={integer(i)for i in ids}
        rows=(await db.execute(query.where(School.id.in_(selected)))).all()
        if {r.id for r in rows}!=selected:raise ClassificationError('scope_changed')
    elif data.get('scope')=='district':rows=(await db.execute(query)).all()
    else:raise ClassificationError('invalid')
    if not rows:raise ClassificationError('choose_schools')
    return rows

def school_snapshot(school,profile):
    return (school.id,school.name,school.district_id,profile.id if profile else None,profile.academic_year_start if profile else None,profile.school_kind if profile else 'unknown',profile.locality if profile else 'unknown',str(profile.changed_at)if profile else None)

def source_version(year,schools,profiles):
    return hashlib.sha256(json.dumps([year,[school_snapshot(s,profiles.get(s.id))for s in schools]],ensure_ascii=False).encode()).hexdigest()

async def preview(db,data,lock=False):
    year=integer(data.get('classification_year'),2000,2100)
    kind=str(data.get('school_kind')or'');locality=str(data.get('locality')or'');mode=str(data.get('write_mode')or'')
    if kind not in ('',*KINDS)or locality not in ('','urban','rural')or not(kind or locality)or mode not in ('missing','replace'):raise ClassificationError('invalid')
    schools=await targets(db,data);ids=[s.id for s in schools]
    if lock:
        if db.bind.dialect.name=='postgresql':
            await db.execute(text('SELECT pg_advisory_xact_lock(731209, id) FROM (SELECT unnest(CAST(:ids AS integer[])) AS id ORDER BY id) AS locked'),{'ids':ids})
        await reference_lock(db)
        schools=await targets(db,data,True)
        if [s.id for s in schools]!=ids:raise ClassificationError('stale')
    profiles=await effective(db,ids,year)
    changes=[];snapshot=[]
    for school in schools:
        p=profiles.get(school.id);before_kind=p.school_kind if p else'unknown';before_locality=p.locality if p else'unknown'
        after_kind=kind if kind and(mode=='replace'or before_kind=='unknown')else before_kind
        after_locality=locality if locality and(mode=='replace'or before_locality=='unknown')else before_locality
        snapshot.append(school_snapshot(school,p))
        if (before_kind,before_locality)!=(after_kind,after_locality):changes.append(dict(id=school.id,name=school.name,before_kind=before_kind,before_locality=before_locality,school_kind=after_kind,locality=after_locality,profile=p))
    payload=[year,kind,locality,mode,str(data.get('scope')),str(data.get('region_id')),str(data.get('district_id')),snapshot]
    fingerprint=hashlib.sha256(json.dumps(payload,ensure_ascii=False).encode()).hexdigest()
    return dict(year=year,schools=schools,changes=changes,selected=len(schools),changed=len(changes),skipped=len(schools)-len(changes),fingerprint=fingerprint,source_version=source_version(year,schools,profiles))

async def apply(db,data,user_id,expected,source_only=False):
    result=await preview(db,data,True)
    if result['source_version'if source_only else'fingerprint']!=expected:raise ClassificationError('stale')
    now=datetime.now(timezone.utc)
    for change in result['changes']:
        p=change['profile']
        if not p or p.academic_year_start!=result['year']:
            p=Profile(school_id=change['id'],academic_year_start=result['year']);db.add(p)
        p.school_kind=change['school_kind'];p.locality=change['locality'];p.changed_by=user_id;p.changed_at=now
    await db.flush();return result
