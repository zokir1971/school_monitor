"""Portable reference-data upsert. Existing IDs and authored names are preserved."""
import json,hashlib,re,unicodedata
from pathlib import Path
from sqlalchemy import select
from app.modules.education.models import Subject,SubjectCategory
from app.modules.education.helpers.curriculum_policy import canonical_role

DATA=Path(__file__).resolve().parents[1]/'data/tup_subject_reference.json'

def normalized(value):return ' '.join(re.sub(r'[^\w]+',' ',unicodedata.normalize('NFKC',value or '').casefold().replace('ё','е')).split())

def definitions():
    data=json.loads(DATA.read_text(encoding='utf-8'))
    assert data['format']=='school-monitor.subject-reference.v1'
    return data

def resolve(subjects,data=None,overrides=None):
    data=data or definitions();overrides=overrides or {};byid={s.id:s for s in subjects};bycode={s.code:s for s in subjects};names={}
    for s in subjects:
        for name in [s.name_kz,s.name_ru]:
            if name:names.setdefault(normalized(name),set()).add(s.id)
    resolved={};conflicts=[];new=[];inactive=[];updates=[]
    known={d['code']for d in data['subjects']}
    if set(overrides)-known:raise ValueError('Unknown mapping codes')
    used={}
    for d in data['subjects']:
        candidates=set()
        aliases={normalized(s)for s in [d['name_kz'],d['name_ru']]+d['aliases']}
        for alias in aliases:candidates.update(names.get(alias,set()))
        if d['code']in bycode:candidates.add(bycode[d['code']].id)
        chosen=overrides.get(d['code'])
        if chosen is not None:
            if type(chosen)is not int or chosen not in byid:raise ValueError('Invalid mapping for '+d['code'])
            if d['code']in bycode and bycode[d['code']].id!=chosen:raise ValueError('Conflicting existing code '+d['code'])
        elif len(candidates)==1:chosen=next(iter(candidates))
        elif candidates:
            conflicts.append(dict(code=d['code'],reason='ambiguous',candidates=sorted(candidates),name_ru=d['name_ru']));continue
        if chosen is None:new.append(d);continue
        if d['code']in bycode and chosen==bycode[d['code']].id and d['code']not in overrides:
            existing_names={normalized(byid[chosen].name_kz),normalized(byid[chosen].name_ru)}
            if not(existing_names & aliases):
                conflicts.append(dict(code=d['code'],reason='code_label_mismatch',subject_id=chosen));continue
        if chosen in used:
            conflicts.append(dict(code=d['code'],reason='two_reference_entries_match_one_subject',subject_id=chosen,other=used[chosen]));continue
        used[chosen]=d['code'];s=byid[chosen]
        if not s.is_active:inactive.append(dict(code=d['code'],subject_id=s.id,name_ru=s.name_ru));continue
        resolved[d['code']]=s.id
        # Only missing or legacy-equivalent metadata is filled automatically.
        role=s.curriculum_role
        if role is not None and canonical_role(role)!=d['curriculum_role']:
            conflicts.append(dict(code=d['code'],reason='policy_mismatch',subject_id=s.id,current=role,proposed=d['curriculum_role']));continue
        values={}
        if role is None or canonical_role(role)!=role:values['curriculum_role']=d['curriculum_role']
        if s.category_id is None:values['category_code']=d['category_code']
        if values:updates.append(dict(subject_id=s.id,code=d['code'],values=values))
    return dict(resolved=resolved,new=new,updates=updates,conflicts=conflicts,inactive=inactive)

async def prepare(db,overrides=None,lock=False):
    q=select(Subject).order_by(Subject.id);cq=select(SubjectCategory).order_by(SubjectCategory.id)
    if lock:q=q.with_for_update().execution_options(populate_existing=True);cq=cq.with_for_update().execution_options(populate_existing=True)
    cats=list((await db.scalars(cq)).all());subjects=list((await db.scalars(q)).all());data=definitions()
    plan=resolve(subjects,data,overrides)
    existing={c.code:c for c in cats}
    plan['categories_new']=[d for d in data['categories']if d['code']not in existing]
    plan['source_sha256']=data['source_sha256'];plan['dataset_sha256']=hashlib.sha256(DATA.read_bytes()).hexdigest()
    plan['existing_subjects']=[dict(id=s.id,code=s.code,name_kz=s.name_kz,name_ru=s.name_ru,category_id=s.category_id,curriculum_role=s.curriculum_role,is_active=s.is_active)for s in subjects]
    plan['existing_categories']=[dict(id=c.id,code=c.code,name_kz=c.name_kz,name_ru=c.name_ru,sort_order=c.sort_order)for c in cats]
    plan['summary']=dict(reference_subjects=len(data['subjects']),existing_matched=len(plan['resolved']),new_subjects=len(plan['new']),metadata_fills=len(plan['updates']),new_categories=len(plan['categories_new']),conflicts=len(plan['conflicts']),inactive=len(plan['inactive']))
    return plan

async def apply(db,plan):
    if plan['conflicts']or plan['inactive']:raise ValueError('Reference conflicts or inactive matches; inspect the report before applying')
    categories={c.code:c for c in(await db.scalars(select(SubjectCategory))).all()}
    for d in plan['categories_new']:
        c=SubjectCategory(**d);db.add(c);await db.flush();categories[c.code]=c
    resolved=dict(plan['resolved']);created=[]
    for d in plan['new']:
        s=Subject(code=d['code'],name_kz=d['name_kz'],name_ru=d['name_ru'],category_id=categories[d['category_code']].id,curriculum_role=d['curriculum_role'],is_active=True,sort_order=100)
        db.add(s);await db.flush();created.append(s.id);resolved[d['code']]=s.id
    for update in plan['updates']:
        s=await db.get(Subject,update['subject_id'])
        for key,value in update['values'].items():
            if key=='category_code':s.category_id=categories[value].id
            else:setattr(s,key,value)
    await db.flush();return dict(created_subject_ids=created,resolved=resolved)


def reference_alias_index(subjects):
    """Use curated aliases only if the current dictionary resolves them unambiguously."""
    data=definitions();r=resolve(subjects,data)
    conflicted={x['code']for x in r['conflicts']}|{x['code']for x in r['inactive']}
    aliases={}
    for d in data['subjects']:
        sid=r['resolved'].get(d['code'])
        if sid is None or d['code']in conflicted:continue
        for name in [d['name_kz'],d['name_ru']]+d['aliases']:aliases.setdefault(normalized(name),set()).add(sid)
    return aliases
