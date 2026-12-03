"""Subject availability belongs to a published normative version, never to all schools at once."""
from collections import defaultdict
from app.core.ui_locale_context import ui_locale

def fail(ru,kk):raise ValueError(kk if ui_locale.get()=='kk' else ru)

from sqlalchemy import select,text
from app.modules.education.models import CurriculumSubjectRule as Rule,Subject,SchoolClass
from app.modules.education.models_study_plans import CurriculumVersion as Version,CurriculumVersionLine as Norm,SchoolStudyPlan as Plan,SchoolStudyPlanLine as Allocation
from app.modules.education.helpers.curriculum_policy import canonical_role,POLICIES
from app.modules.education.helpers.study_plan_policy import applicable

async def reference_lock(db):
    if db.bind.dialect.name=='postgresql':await db.execute(text('SELECT pg_advisory_xact_lock(731209,0)'))

async def ensure(db,version_ids=None):
    await reference_lock(db)
    q=select(Version).where(Version.status=='published',Version.delivery=='classroom')
    if version_ids is not None:q=q.where(Version.id.in_(sorted(set(version_ids))))
    versions=list((await db.scalars(q)).all());ids=[v.id for v in versions]
    if not ids:return 0
    norms=list((await db.scalars(select(Norm).where(Norm.version_id.in_(ids)))).all())
    subjects={s.id:s for s in(await db.scalars(select(Subject).where(Subject.id.in_({n.subject_id for n in norms})))).all()}
    rules=list((await db.scalars(select(Rule).where((Rule.curriculum_version_id.in_(ids))|(Rule.curriculum_version_id.is_(None))))).all())
    existing={(r.curriculum_version_id,r.subject_id):r for r in rules if r.curriculum_version_id is not None}
    globals=[r for r in rules if r.curriculum_version_id is None and r.is_active]
    byversion={v.id:v for v in versions};created=0
    for n in norms:
        if (n.version_id,n.subject_id)in existing:continue
        v=byversion[n.version_id];s=subjects.get(n.subject_id)
        if not s or not s.is_active:fail('ТУП содержит неактивный предмет. Проверьте справочник суперадминистратора.','ҮОЖ ішінде белсенді емес пән бар. Суперадминистратор анықтамалығын тексеріңіз.')
        role=canonical_role(s.curriculum_role)
        if role not in POLICIES:fail('Для предмета не задана корректная политика преподавания.','Пән үшін дұрыс оқыту ережесі белгіленбеген.')
        same=[r for r in globals if r.instruction_language==v.language and r.grade_level==v.grade and r.education_track in ('',v.track)]
        exact=[r for r in same if r.subject_id==s.id and canonical_role(r.subject_role)==role]
        candidate=max(exact,key=lambda r:bool(r.education_track),default=None)
        inherited=[r for r in same if canonical_role(r.subject_role)==role]if role!='general'else[]
        # A threshold is inherited only from existing explicit configuration, never inferred as 20.
        thresholds={r.split_threshold for r in inherited}
        threshold=candidate.split_threshold if candidate else(next(iter(thresholds))if len(thresholds)==1 else None)
        profile=None  # MO membership is configured by each school, independently of normative rules.
        r=Rule(curriculum_version_id=v.id,instruction_language=v.language,grade_level=v.grade,education_track=v.track,
            subject_id=s.id,subject_role=role,method_profile_id=profile,split_threshold=threshold,is_active=True)
        db.add(r);existing[(v.id,s.id)]=r;created+=1
    await db.flush();return created

async def approved_class_rules(db,school_id,year):
    plans=list((await db.scalars(select(Plan).join(SchoolClass,(SchoolClass.id==Plan.class_id)&(SchoolClass.school_id==Plan.school_id)).where(
        Plan.school_id==school_id,Plan.status=='approved',SchoolClass.academic_year_start==year,SchoolClass.is_active.is_(True)))).all())
    if not plans:return {}
    version_ids={p.version_id for p in plans};await ensure(db,version_ids)
    from app.modules.education.services.foreign_language_service import mapping,effective_rules,check_collisions
    from app.modules.education.helpers.study_plan_i18n import translator
    from app.modules.education.helpers.study_plan_policy import StudyPlanError
    mapped=await mapping(db,school_id,year)
    try:await effective_rules(db,version_ids,mapped)
    except StudyPlanError as exc:raise ValueError(translator(ui_locale.get())(str(exc)))from exc
    classes={c.id:c for c in(await db.scalars(select(SchoolClass).where(SchoolClass.school_id==school_id,SchoolClass.academic_year_start==year))).all()}
    versions={v.id:v for v in(await db.scalars(select(Version).where(Version.id.in_(version_ids)))).all()}
    chosen=(await db.execute(select(Allocation.plan_id,Norm.subject_id).join(Norm,(Norm.id==Allocation.version_line_id)&(Norm.version_id==Allocation.version_id)).where(
        Allocation.plan_id.in_([p.id for p in plans]),Allocation.weekly>0))).all()
    try:check_collisions(chosen,mapped)
    except StudyPlanError as exc:raise ValueError(translator(ui_locale.get())(str(exc)))from exc
    selected=defaultdict(set);sources=defaultdict(dict)
    for pid,sid in chosen:
        target=mapped.get(sid,sid);selected[pid].add(target);sources[pid][target]=sid
    rules={(r.curriculum_version_id,r.subject_id):r for r in(await db.scalars(select(Rule).where(Rule.curriculum_version_id.in_(version_ids)))).all()}
    active=set((await db.scalars(select(Subject.id).where(Subject.is_active.is_(True)))).all())
    result={}
    for p in plans:
        if not applicable(versions[p.version_id],classes[p.class_id])or not selected[p.id]:fail('Утверждённый рабочий план не соответствует классу. Проверьте его редакцию.','Бекітілген жұмыс жоспары сыныпқа сәйкес емес. Оның редакциясын тексеріңіз.')
        rows=[rules.get((p.version_id,sid))for sid in sorted(selected[p.id])]
        if any(r is None or not r.is_active or r.subject_id not in active for r in rows):fail('В утверждённом плане отсутствует активное правило предмета.','Бекітілген жоспарда пәннің белсенді ережесі жоқ.')
        from types import SimpleNamespace
        effective=[]
        for row in rows:
            values={column.name:getattr(row,column.name)for column in Rule.__table__.columns}
            original=sources[p.id][row.subject_id]
            source=rules.get((p.version_id,original))if original!=row.subject_id else None
            values['split_source_rule_id']=source.id if source else None
            if source:values['split_parent_rule_id']=source.id
            effective.append(SimpleNamespace(**values))
        result[p.class_id]=effective
    return result
