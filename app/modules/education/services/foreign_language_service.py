"""School-year implementation of generic foreign-language subjects; normative text stays intact."""
from datetime import datetime,timezone
from sqlalchemy import select,func
from app.modules.education.models import Subject,SubjectCategory,CurriculumSubjectRule as Rule,SchoolClass
from app.modules.education.models_study_plans import SchoolForeignLanguageChoice as Choice,SchoolStudyPlan as Plan,SchoolStudyPlanLine as Allocation,CurriculumVersionLine as Norm,CurriculumVersion as Version
from app.modules.education.helpers.study_plan_policy import StudyPlanError as Error
from app.modules.education.helpers.teacher_subject_choices import normalized
from app.modules.education.helpers.curriculum_policy import canonical_role
from app.modules.education.services.version_curriculum_rules import reference_lock

GENERIC={'foreign_language':{'шетел тілі','шет тілі','иностранный язык','foreign language'},'second_foreign_language':{'екінші шетел тілі','второй иностранный язык','second foreign language'}}
LANGUAGES=[('english','Ағылшын тілі','Английский язык'),('german','Неміс тілі','Немецкий язык'),('french','Француз тілі','Французский язык')]

def generic(subject):
    if subject.code in GENERIC:return subject.code
    names={normalized(subject.name_kz),normalized(subject.name_ru)}
    return next((key for key,aliases in GENERIC.items()if names&aliases),None)

async def current(db,school_id,year):
    return await db.scalar(select(Choice).where(Choice.school_id==school_id,Choice.academic_year_start==year,Choice.is_active.is_(True)))

async def options(db):
    return [s for s in(await db.scalars(select(Subject).where(Subject.is_active.is_(True)).order_by(Subject.sort_order,Subject.id))).all()if canonical_role(s.curriculum_role)=='english'and not generic(s)]

async def catalog(db):
    """Explicit superuser action; never merge duplicate subjects or rename existing IDs."""
    await reference_lock(db)
    category=await db.scalar(select(SubjectCategory).where(SubjectCategory.code=='language_literature'))
    if not category:raise Error('foreign_catalog_conflict')
    subjects=list((await db.scalars(select(Subject))).all())
    for code,kk,ru in LANGUAGES:
        aliases={normalized(code),normalized(kk),normalized(ru)}
        matches=[s for s in subjects if s.code==code or {normalized(s.name_kz),normalized(s.name_ru)}&aliases]
        if len(matches)>1:raise Error('foreign_catalog_conflict')
        if matches:
            if not matches[0].is_active or canonical_role(matches[0].curriculum_role)!='english':raise Error('foreign_catalog_conflict')
        else:
            subject=Subject(code=code,name_kz=kk,name_ru=ru,category_id=category.id,curriculum_role='english',is_active=True)
            db.add(subject);subjects.append(subject)
    await db.flush()

async def mapping(db,school_id,year):
    choice=await current(db,school_id,year)
    if choice is None:return {}
    subjects=list((await db.scalars(select(Subject))).all())
    available={s.id:s for s in subjects if s.is_active and canonical_role(s.curriculum_role)=='english'and not generic(s)}
    if choice.primary_subject_id not in available or(choice.secondary_subject_id and choice.secondary_subject_id not in available):
        from app.core.ui_locale_context import ui_locale
        from app.modules.education.helpers.study_plan_i18n import translator
        raise ValueError(translator(ui_locale.get())('foreign_inactive'))
    values={'foreign_language':choice.primary_subject_id,'second_foreign_language':choice.secondary_subject_id}
    return {s.id:values[generic(s)]for s in subjects if generic(s)and values[generic(s)]}

def check_collisions(rows,mapped):
    by_plan={}
    for pid,sid in rows:
        target=mapped.get(sid,sid);old=by_plan.setdefault(pid,{}).get(target)
        if old is not None and old!=sid:raise Error('foreign_distinct')
        by_plan[pid][target]=sid

async def save(db,school_id,year,primary,secondary,user_id,expected_revision=None):
    if not 2000<=year<=2100:raise Error('fields')
    from app.modules.education.repositories.school_scope_repo import SchoolScopeRepo
    if db.bind.dialect.name=='postgresql':await SchoolScopeRepo.lock_import(db,school_id=school_id)
    await reference_lock(db)
    available={s.id:s for s in await options(db)}
    if primary not in available or(secondary and secondary not in available):raise Error('foreign_selection')
    if primary==secondary:raise Error('foreign_distinct')
    subjects=list((await db.scalars(select(Subject))).all())
    values={'foreign_language':primary,'second_foreign_language':secondary}
    mapped={s.id:values[generic(s)]for s in subjects if generic(s)and values[generic(s)]}
    rows=(await db.execute(select(Plan.id,Norm.subject_id).join(Allocation,(Allocation.plan_id==Plan.id)&(Allocation.version_id==Plan.version_id))
        .join(Norm,(Norm.id==Allocation.version_line_id)&(Norm.version_id==Allocation.version_id)).join(SchoolClass,SchoolClass.id==Plan.class_id)
        .where(Plan.school_id==school_id,SchoolClass.school_id==school_id,SchoolClass.academic_year_start==year,
            Plan.status.in_(['draft','approved']),Allocation.weekly>0))).all()
    if not secondary and any(sid in {s.id for s in subjects if generic(s)=='second_foreign_language'}for _,sid in rows):raise Error('foreign_second_required')
    check_collisions(rows,mapped)
    old=await current(db,school_id,year)
    if old and(old.primary_subject_id,old.secondary_subject_id)==(primary,secondary):return
    if expected_revision is not None and expected_revision!=(old.revision if old else 0):raise Error('foreign_stale')
    revision=(await db.scalar(select(func.max(Choice.revision)).where(Choice.school_id==school_id,Choice.academic_year_start==year)))or 0
    if old:old.is_active=False
    await db.flush()
    db.add(Choice(school_id=school_id,academic_year_start=year,revision=revision+1,primary_subject_id=primary,
        secondary_subject_id=secondary,is_active=True,changed_by=user_id,changed_at=datetime.now(timezone.utc)))
    await db.flush()

async def effective_rules(db,version_ids,mapped):
    if not mapped:return
    await reference_lock(db)
    versions={v.id:v for v in(await db.scalars(select(Version).where(Version.id.in_(version_ids)))).all()}
    rules=list((await db.scalars(select(Rule).where((Rule.curriculum_version_id.in_(version_ids))|Rule.curriculum_version_id.is_(None)))).all())
    scoped={(r.curriculum_version_id,r.subject_id):r for r in rules if r.curriculum_version_id is not None}
    norms=(await db.execute(select(Norm.version_id,Norm.subject_id).where(Norm.version_id.in_(version_ids)))).all()
    for vid,sid in norms:
        target=mapped.get(sid)
        if not target or(vid,target)in scoped:continue
        version=versions[vid];source=scoped.get((vid,sid))
        if not source or not source.is_active:raise Error('foreign_rule')
        candidates=[r for r in rules if r.curriculum_version_id is None and r.is_active and r.subject_id==target and r.instruction_language==version.language and r.grade_level==version.grade and r.education_track in ('',version.track)and canonical_role(r.subject_role)=='english']
        exact=max(candidates,key=lambda r:bool(r.education_track),default=None)
        rule=Rule(curriculum_version_id=vid,subject_id=target,instruction_language=version.language,grade_level=version.grade,
            education_track=version.track,subject_role='english',split_threshold=exact.split_threshold if exact else source.split_threshold,
            method_profile_id=None,is_active=True,split_parent_rule_id=source.id)
        db.add(rule);scoped[(vid,target)]=rule
    await db.flush()
