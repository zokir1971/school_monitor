from datetime import datetime,timezone
from collections import defaultdict
from sqlalchemy import select,text
from app.modules.education.models import Subject
from app.modules.education.models_study_plans import CurriculumVersion as Version,CurriculumVersionLine as Norm
from app.modules.education.models_curriculum_import import CurriculumImport as Import
from app.modules.education.helpers.curriculum_package import decode,expand,canonical,digest,normalized,HEADER_KEYS,LINE_KEYS
from app.modules.education.helpers.study_plan_policy import StudyPlanError as Error
from app.modules.education.services.study_plan_service import StudyPlanService as Plans

async def catalog_lock(db):
    if db.bind.dialect.name=='postgresql':await db.execute(text('SELECT pg_advisory_xact_lock(731348,0)'))

async def owned(db,uid,iid,lock=False):
    q=select(Import).where(Import.id==iid,Import.owner_id==uid)
    if lock:q=q.with_for_update().execution_options(populate_existing=True)
    row=await db.scalar(q)
    if not row:raise Error('missing')
    return row

def signature(header,lines):
    return digest(dict(header={k:header[k]for k in HEADER_KEYS},lines=sorted(
        [{k:r[k]for k in LINE_KEYS}for r in lines],key=lambda r:(r['subject_id'],r['component']))))

async def review(db,item,mapping=None):
    variants,sources=expand(item.payload)
    subjects=list((await db.scalars(select(Subject).where(Subject.is_active.is_(True)).order_by(Subject.id))).all())
    byid={s.id:s for s in subjects};bycode={s.code:s.id for s in subjects};byname=defaultdict(set)
    for s in subjects:
        for name in [s.name_ru,s.name_kz]:
            if name:byname[normalized(name)].add(s.id)
    from app.modules.education.services.subject_reference_bootstrap import reference_alias_index
    for name,ids in reference_alias_index(subjects).items():byname[name].update(ids)
    supplied=item.mapping if mapping is None else mapping
    if set(supplied)-{s['key']for s in sources}:raise Error('package_mapping')
    resolved={};matches=[]
    for source in sources:
        code=source['subject_code'];exact=({bycode[code]}if code in bycode else set())if code else byname[normalized(source['source_name'])]
        chosen=supplied.get(source['key'])
        if chosen in (None,''):chosen=next(iter(exact))if len(exact)==1 else None
        if chosen is not None:
            try:chosen=int(chosen)
            except (ValueError,TypeError):raise Error('package_mapping')from None
            if chosen not in byid:raise Error('package_mapping')
            resolved[source['key']]=chosen
        matches.append(dict(source,selected=chosen,candidates=sorted(exact)))
    codes=[v['code']for v in variants]
    existing=list((await db.scalars(select(Version).where(Version.code.in_(codes)).order_by(Version.id))).all())
    norms=list((await db.scalars(select(Norm).where(Norm.version_id.in_([v.id for v in existing])).order_by(Norm.id))).all())if existing else[]
    latest={};byversion=defaultdict(list)
    for v in existing:
        if v.code not in latest or latest[v.code].revision<v.revision:latest[v.code]=v
    for row in norms:byversion[row.version_id].append(row)
    compiled=[];issues=[];summary=dict(new=0,changed=0,unchanged=0,blocked=0,variants=len(variants),appendices=len(item.payload['appendices']))
    for v in variants:
        lines=[];used=set();blocked=False
        for line in v['lines']:
            sid=resolved.get(line['source_key'])
            if sid is None:blocked=True;continue
            if (sid,line['component'])in used:blocked=True;issues.append('duplicate');continue
            used.add((sid,line['component']));s=byid[sid]
            name_ru=line['name_ru']or s.name_ru or '';name_kk=line['name_kk']or s.name_kz or ''
            if not name_ru.strip()or not name_kk.strip():blocked=True;issues.append('package_names')
            lines.append(dict(line,subject_id=sid,name_ru=name_ru,name_kk=name_kk))
        prev=latest.get(v['code']);old_sig=None
        if prev:old_sig=signature({k:getattr(prev,k)for k in HEADER_KEYS},[{k:getattr(r,k)for k in LINE_KEYS}for r in byversion[prev.id]])
        current=signature(v['header'],lines)if not blocked else None
        state='blocked'if blocked else'unchanged'if current==old_sig else'changed'if prev else'new'
        if prev and state=='changed'and prev.status=='draft':state='blocked';issues.append('package_draft_conflict')
        summary[state]+=1
        changes=[]
        if prev and not blocked and current!=old_sig:
            for k in HEADER_KEYS:
                old=canonical(getattr(prev,k));new=canonical(v['header'][k])
                if old!=new:changes.append(dict(field=k,subject='',old=old,new=new))
            oldlines={(r.subject_id,r.component):r for r in byversion[prev.id]}
            newlines={(r['subject_id'],r['component']):r for r in lines}
            for key in sorted(set(oldlines)|set(newlines)):
                old=oldlines.get(key);new=newlines.get(key)
                for k in LINE_KEYS[1:]:
                    before=canonical(getattr(old,k))if old else '—'
                    after=canonical(new[k])if new else '—'
                    if before!=after:changes.append(dict(field=k,subject=(new['name_ru']if new else old.name_ru),old=before,new=after))
        compiled.append(dict(v,lines=lines,changes=changes,state=state,previous_id=prev.id if prev else None,previous_revision=prev.revision if prev else None))
    stamp=digest(dict(payload=item.payload,mapping=resolved,
        subjects=[dict(id=s.id,code=s.code,ru=s.name_ru,kk=s.name_kz)for s in subjects],
        versions=[dict(id=v.id,revision=v.revision,status=v.status,header={k:getattr(v,k)for k in HEADER_KEYS},lines=[{k:getattr(r,k)for k in LINE_KEYS}for r in byversion[v.id]])for v in existing]))
    return dict(item=item,sources=matches,subjects=subjects,mapping=resolved,variants=compiled,summary=summary,
        issues=sorted(set(issues)),fingerprint=stamp,ready=not summary['blocked']and len(resolved)==len(sources))

async def stage(db,uid,filename,data):
    import hashlib
    payload=decode(data)
    item=Import(owner_id=uid,filename=filename[:255],source_sha256=hashlib.sha256(data).hexdigest(),payload=payload)
    db.add(item);await db.flush();return item.id

async def check(db,uid,iid,mapping):
    item=await owned(db,uid,iid,True)
    if item.status!='preview':raise Error('package_applied')
    report=await review(db,item,mapping)
    item.mapping={k:v for k,v in report['mapping'].items()}
    item.checked_revision=report['fingerprint']if report['ready']else None
    await db.flush();return report

async def apply(db,uid,iid,stamp):
    item=await owned(db,uid,iid,True)
    if item.status=='applied':return item.result
    if not item.checked_revision or stamp!=item.checked_revision:raise Error('package_check_first')
    await catalog_lock(db)
    # Lock existing families in ascending order; concurrent manual editing must not be overwritten.
    variants,_=expand(item.payload)
    await db.scalars(select(Version).where(Version.code.in_([v['code']for v in variants])).order_by(Version.id).with_for_update().execution_options(populate_existing=True))
    report=await review(db,item)
    if not report['ready']or report['fingerprint']!=item.checked_revision:raise Error('package_stale')
    created=[];skipped=[];signatures={}
    for row in report['variants']:
        if row['state']=='unchanged':skipped.append(row['previous_id']);continue
        v=Version(code=row['code'],revision=(row['previous_revision']or 0)+1,created_by=uid,**row['header'])
        db.add(v);await db.flush();created.append(v.id);signatures[str(v.id)]=signature(row['header'],row['lines'])
        db.add_all([Norm(version_id=v.id,**{k:line[k]for k in LINE_KEYS})for line in row['lines']])
    item.status='applied';item.result=dict(created=created,unchanged=skipped,signatures=signatures)
    await db.flush();return item.result

async def publish_batch(db,uid,iid,confirmed):
    item=await owned(db,uid,iid,True)
    if item.status!='applied' or not confirmed:raise Error('confirm')
    ids=sorted(item.result.get('created',[]))
    if not ids:return
    # Shared savepoint makes the batch atomic even for callers that catch an error.
    async with db.begin_nested():
        rows=list((await db.scalars(select(Version).where(Version.id.in_(ids)).order_by(Version.id).with_for_update().execution_options(populate_existing=True))).all())
        if len(rows)!=len(ids)or any(v.created_by!=uid for v in rows):raise Error('package_stale')
        norms=list((await db.scalars(select(Norm).where(Norm.version_id.in_(ids)).order_by(Norm.id))).all())
        active=set((await db.scalars(select(Subject.id).where(Subject.is_active.is_(True)))).all())
        if any(n.subject_id not in active for n in norms):raise Error('package_stale')
        byversion=defaultdict(list)
        for n in norms:byversion[n.version_id].append(n)
        for v in rows:
            if signature({k:getattr(v,k)for k in HEADER_KEYS},[{k:getattr(n,k)for k in LINE_KEYS}for n in byversion[v.id]])!=item.result['signatures'].get(str(v.id)):raise Error('package_stale')
            if v.status=='draft':
                Plans.validate_publication(v,byversion[v.id],True)
                v.status='published';v.published_by=uid;v.published_at=datetime.now(timezone.utc)
        await db.flush()
        from app.modules.education.services.version_curriculum_rules import ensure
        try:await ensure(db,ids)
        except ValueError as exc:raise Error('fields')from exc

async def delete_preview(db,uid,iid):
    item=await owned(db,uid,iid,True)
    if item.status!='preview' or item.result.get('created') or item.result.get('unchanged'):
        raise Error('package_delete_preview_only')
    await db.delete(item);await db.flush()
