"""Explicit school classification and audited yearly subgroup policies. No inferred geography."""
from dataclasses import dataclass
from datetime import datetime,timezone
import hashlib,json
from sqlalchemy import select,func
from app.modules.education.models_study_plans import SchoolGroupingProfile as Profile,SubjectGroupingPolicy as Policy
from app.modules.education.models import CurriculumSubjectRule as Rule,Subject
from app.modules.org.models import School
from app.modules.education.helpers.study_plan_policy import StudyPlanError as Error
from app.modules.education.services.version_curriculum_rules import reference_lock
from app.modules.education.helpers.study_plan_i18n import translator
from app.core.ui_locale_context import ui_locale

KINDS=('general','small','profile','specialized','special')
MODES=('whole','locality','fixed','always','manual','capacity','gender')

def error(key):raise ValueError(translator(ui_locale.get())(key))

async def context(db,school_id,year):
    return await db.scalar(select(Profile).where(Profile.school_id==school_id,Profile.academic_year_start<=year).order_by(Profile.academic_year_start.desc()).limit(1))

async def policies(db,year,school_id=None,version_id=None):
    query=select(Policy).where(Policy.academic_year_start==year,Policy.is_active.is_(True))
    if school_id is not None:query=query.where(Policy.target_school_id.is_(None)|(Policy.target_school_id==school_id))
    if version_id is not None:query=query.where(Policy.rule_id.in_(select(Rule.id).where(Rule.curriculum_version_id==version_id)))
    return list((await db.scalars(query)).all())

def eligible(subject,rule,small=False):
    role=rule.subject_role;grade=rule.grade_level;lang=rule.instruction_language
    code=subject.code.casefold();name=(subject.name_ru or '')+' '+subject.name_kz
    if role=='english':return True
    if role in ('kz_language','kz_literature','kz_combined')and lang!='kz':return True
    if role in ('ru_language','ru_combined')and lang!='ru':return True
    if 'информат'in name.casefold()or code=='informatics':return grade>=5
    if any(x in name.casefold()for x in ('көркем еңбек','художественный труд','технология')):return grade>=5
    if not small and ('цифров'in name.casefold()or 'цифрл'in name.casefold()):return 2<=grade<=4
    return False

@dataclass
class Decision:
    count:int
    manual:bool=False
    limit:int=2
    policy_id:int|None=None
    label:str=''
    basis:str=''
    minimum:int=1
    gender:bool=False

def resolve(rule,subject,profile,all_policies,all_rules,count,offer=None,class_id=None,school_id=None):
    kind=profile.school_kind if profile else 'unknown';year=profile.academic_year_start if profile else None
    school_id=school_id or(getattr(offer,'school_id',None)if offer else getattr(profile,'school_id',None))
    class_id=class_id or(getattr(offer,'school_class_id',None)if offer else None)
    def target_matches(p):return(getattr(p,'target_school_id',None)is None or p.target_school_id==school_id)and(getattr(p,'target_class_id',None)is None or p.target_class_id==class_id)
    def candidates_for(rule_id):
        potential=[p for p in all_policies if p.rule_id==rule_id and target_matches(p)]
        found=[p for p in potential if p.school_kind in ('any',kind)]
        if potential and not found:
            if kind=='unknown':error('grouping_school_missing')
            if kind=='small':error('grouping_small_missing')
            if kind in ('specialized','special'):error('grouping_special_missing')
        return found
    candidates=candidates_for(rule.id)
    visited={rule.id};parent=getattr(rule,'split_source_rule_id',None)or(offer.split_source_rule_id if offer else None)or rule.split_parent_rule_id
    while not candidates and parent:
        if parent in visited:error('grouping_cycle')
        visited.add(parent);ancestor=all_rules.get(parent)
        if ancestor is None:break
        candidates=candidates_for(parent)
        parent=ancestor.split_parent_rule_id
    policy=max(candidates,key=lambda p:(3 if getattr(p,'target_class_id',None)else 2 if getattr(p,'target_school_id',None)else 1 if p.school_kind==kind else 0),default=None)
    mode=policy.mode if policy else('whole'if rule.split_threshold is None else'locality'if rule.split_threshold==20 else'fixed')
    groups=policy.group_count if policy else 2
    threshold=policy.threshold if policy else rule.split_threshold
    if mode=='gender':return Decision(2,label='gender',basis=policy.basis,gender=True)
    if mode=='whole':return Decision(1,label='whole',basis=policy.basis if policy else'')
    if mode=='locality':
        if profile is None or profile.locality=='unknown'or kind=='unknown':error('grouping_school_missing')
        if kind in ('specialized','special')and policy is None:error('grouping_special_missing')
        if kind=='small'and(policy is None or policy.school_kind!='small'):
            if policy is None and eligible(subject,rule,True):threshold=16
            else:error('grouping_small_missing')
        else:threshold=(policy.urban_threshold if profile.locality=='urban'else policy.rural_threshold)if policy else(24 if profile.locality=='urban'else 20)
    if mode in ('locality','fixed'):
        if threshold is None:error('grouping_invalid')
        groups=groups if count>=threshold else 1
    elif mode=='capacity':groups=max(1,(count+policy.max_group_size-1)//policy.max_group_size)
    elif mode=='manual':
        same=offer is not None and offer.manual_policy_id==policy.id and offer.manual_confirmed
        groups=offer.manual_group_count if same else(offer.group_count if offer and offer.split_enabled and policy.min_group_count<=offer.group_count<=policy.group_count else policy.group_count)
        return Decision(groups,True,policy.group_count,policy.id,'manual',policy.basis,policy.min_group_count)
    if groups>10 or(groups>1 and count<groups):error('grouping_not_enough')
    return Decision(groups,label=mode,policy_id=policy.id if policy else None,basis=policy.basis if policy else'')

async def save_school(db,school_id,year,locality,kind,user_id):
    if not 2000<=year<=2100 or locality not in ('unknown','urban','rural')or kind not in ('unknown',*KINDS):raise Error('fields')
    from app.modules.education.repositories.school_scope_repo import SchoolScopeRepo
    if db.bind.dialect.name=='postgresql':await SchoolScopeRepo.lock_import(db,school_id=school_id)
    await reference_lock(db)
    if not await db.scalar(select(School.id).where(School.id==school_id)):raise Error('missing')
    row=await db.scalar(select(Profile).where(Profile.school_id==school_id,Profile.academic_year_start==year))
    if row is None:row=Profile(school_id=school_id,academic_year_start=year);db.add(row)
    row.locality=locality;row.school_kind=kind;row.changed_by=user_id;row.changed_at=datetime.now(timezone.utc);await db.flush()

def number(value,lo=2,hi=1000):
    try:n=int(str(value))
    except (ValueError,TypeError):raise Error('grouping_invalid')from None
    if not lo<=n<=hi:raise Error('grouping_invalid')
    return n

async def save_policy(db,rule_id,year,kind,mode,groups,urban,rural,threshold,capacity,basis,user_id,target_school_id=None,target_class_id=None,minimum=1):
    if not 2000<=year<=2100 or kind not in ('any',*KINDS)or mode not in MODES:raise Error('grouping_invalid')
    groups=2 if mode=='gender'else number(groups,2,10);minimum=number(minimum,1,groups)if mode=='manual'else 1;basis=str(basis).strip()
    if not basis or len(basis)>1000:raise Error('grouping_basis')
    urban=number(urban)if mode=='locality'else None;rural=number(rural)if mode=='locality'else None
    threshold=number(threshold)if mode=='fixed'else None;capacity=number(capacity)if mode=='capacity'else None
    if mode in ('fixed','locality')and min(x for x in (urban,rural,threshold)if x is not None)<groups:raise Error('grouping_invalid')
    if target_class_id:
        from app.modules.education.models import SchoolClass
        target=await db.scalar(select(SchoolClass).where(SchoolClass.id==target_class_id,SchoolClass.academic_year_start==year))
        if not target or(target_school_id and target.school_id!=target_school_id):raise Error('missing')
        target_school_id=target.school_id
    if target_school_id and not await db.scalar(select(School.id).where(School.id==target_school_id)):raise Error('missing')
    if target_school_id:kind='any'
    scope_key='class:'+str(target_class_id)if target_class_id else'school:'+str(target_school_id)if target_school_id else'kind:'+kind
    await reference_lock(db)
    rule=await db.get(Rule,rule_id)
    if not rule or not rule.is_active:raise Error('missing')
    old=await db.scalar(select(Policy).where(Policy.rule_id==rule_id,Policy.academic_year_start==year,Policy.scope_key==scope_key,Policy.is_active.is_(True)))
    if old and(old.mode,old.group_count,old.min_group_count,old.urban_threshold,old.rural_threshold,old.threshold,old.max_group_size,old.basis)==(mode,groups,minimum,urban,rural,threshold,capacity,basis):return
    revision=(await db.scalar(select(func.max(Policy.revision)).where(Policy.rule_id==rule_id,Policy.academic_year_start==year,Policy.scope_key==scope_key)))or 0
    if old:old.is_active=False
    await db.flush()
    db.add(Policy(rule_id=rule_id,academic_year_start=year,school_kind=kind,scope_key=scope_key,target_school_id=target_school_id,target_class_id=target_class_id,revision=revision+1,mode=mode,group_count=groups,min_group_count=minimum,urban_threshold=urban,rural_threshold=rural,threshold=threshold,max_group_size=capacity,basis=basis,is_active=True,changed_by=user_id,changed_at=datetime.now(timezone.utc)))
    await db.flush()

def membership_version(offer,groups,members,students):
    payload=[offer.id,offer.rule_id,offer.partition_mode,offer.manual_policy_id,offer.group_count,offer.manual_confirmed,offer.partition_revision,
        sorted((g.id,g.number,g.is_active)for g in groups),sorted((m.id,m.student_id,m.subgroup_id)for m in members if m.is_active),sorted((s.id,getattr(s,'sex',None))for s in students)]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()

async def defaults(db,version_id,year,user_id):
    """Batch preparation; preserve explicit overrides and never query per subject."""
    from app.modules.education.models_study_plans import CurriculumVersionLine
    await reference_lock(db)
    ids=list(version_id)if isinstance(version_id,(list,tuple,set))else[version_id]
    rules=list((await db.scalars(select(Rule).where(Rule.curriculum_version_id.in_(ids),Rule.is_active.is_(True)))).all())
    if not rules:return
    subjects={s.id:s for s in(await db.scalars(select(Subject).where(Subject.id.in_({r.subject_id for r in rules})))).all()}
    normative_ids=set((await db.execute(select(CurriculumVersionLine.version_id,CurriculumVersionLine.subject_id).where(CurriculumVersionLine.version_id.in_(ids)))).all())
    history=list((await db.scalars(select(Policy).where(Policy.rule_id.in_([r.id for r in rules]),Policy.academic_year_start==year))).all())
    active={(p.rule_id,p.scope_key):p for p in history if p.is_active};revisions={}
    for p in history:revisions[(p.rule_id,p.scope_key)]=max(p.revision,revisions.get((p.rule_id,p.scope_key),0))
    pending=[];now=datetime.now(timezone.utc)
    for rule in rules:
        if(rule.curriculum_version_id,rule.subject_id)not in normative_ids:continue
        global_override=active.get((rule.id,'kind:any'))
        if global_override and not global_override.is_template:continue
        desired=[]
        if eligible(subjects[rule.subject_id],rule):desired.extend([(kind,'locality',24,20,None,'№348 (30, 43, 44); №385')for kind in ('general','profile')])
        if eligible(subjects[rule.subject_id],rule,True):desired.append(('small','fixed',None,None,16,'№385 (96)'))
        for kind,mode,urban,rural,threshold,basis in desired:
            key=(rule.id,'kind:'+kind);old=active.get(key)
            if old and not old.is_template:continue
            if old and(old.mode,old.group_count,old.urban_threshold,old.rural_threshold,old.threshold,old.basis)==(mode,2,urban,rural,threshold,basis):continue
            if old:old.is_active=False
            pending.append(Policy(rule_id=rule.id,academic_year_start=year,school_kind=kind,scope_key=key[1],revision=revisions.get(key,0)+1,mode=mode,group_count=2,min_group_count=1,urban_threshold=urban,rural_threshold=rural,threshold=threshold,max_group_size=None,basis=basis,is_active=True,is_template=True,changed_by=user_id,changed_at=now))
    await db.flush();db.add_all(pending);await db.flush()


async def check_assignment_state(db,school_id,year,class_id,offers):
    from app.modules.education.models import SchoolStudent,SchoolStudentEnrollment
    from app.modules.education.services.gender_group_service import roster,allocation
    from app.modules.education.models import SchoolSubjectSubgroup as Group,SchoolSubjectSubgroupMember as Member
    students=await roster(db,school_id,class_id);count=len(students)
    gender_ids=[o.id for o in offers if o.partition_mode=='gender']
    memberships=(await db.execute(select(Member.class_subject_id,Member.student_id,Group.number).join(Group,Group.id==Member.subgroup_id).where(Member.school_id==school_id,Member.class_subject_id.in_(gender_ids),Member.is_active.is_(True),Group.is_active.is_(True)))).all()if gender_ids else[]
    actual={oid:{}for oid in gender_ids}
    for oid,sid,n in memberships:actual[oid][sid]=n

    cfg=await context(db,school_id,year);configured=await policies(db,year,school_id)
    rules={r.id:r for r in(await db.scalars(select(Rule).where(Rule.id.in_([o.rule_id for o in offers])))).all()}
    parents={r.split_parent_rule_id for r in rules.values()if r.split_parent_rule_id}|{o.split_source_rule_id for o in offers if o.split_source_rule_id}
    if parents:rules.update({r.id:r for r in(await db.scalars(select(Rule).where(Rule.id.in_(parents)))).all()})
    subjects={s.id:s for s in(await db.scalars(select(Subject).where(Subject.id.in_([o.subject_id for o in offers])))).all()}
    for offer in offers:
        if offer.rule_id not in rules or offer.subject_id not in subjects or not subjects[offer.subject_id].is_active:error('grouping_invalid')
        decision=resolve(rules[offer.rule_id],subjects[offer.subject_id],cfg,configured,rules,count,offer)
        if decision.count!=(offer.group_count if offer.split_enabled else 1)or decision.manual!=(offer.partition_mode=='manual')or decision.gender!=(offer.partition_mode=='gender')or(decision.manual and decision.policy_id!=offer.manual_policy_id):error('grouping_pending')
        if decision.manual and not offer.manual_confirmed:error('grouping_manual_required')
        if decision.gender:
            if allocation(students)!=actual.get(offer.id,{}):error('grouping_pending')

