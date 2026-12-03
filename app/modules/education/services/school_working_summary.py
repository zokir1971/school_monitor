"""Read-only current-date workload; annual values are norms, never guessed from calendar days."""
from collections import defaultdict
from decimal import Decimal
from sqlalchemy import select
from app.modules.education.helpers.home_scope import today
from app.modules.education.models import SchoolStudentEnrollment as Enrollment,SchoolStudent as Student,Subject,SubjectCategory
from app.modules.education.models_study_plans import SchoolStudyPlan as Plan,SchoolStudyPlanLine as Allocation,CurriculumVersionLine as Norm,SchoolStudyPlanCourse as Course,CurriculumVersion as Version
from app.modules.education.models_home_education import HomeEducation as Period,HomeStudyPlan as HomePlan,HomeStudyPlanLine as HomeLine
from app.modules.education.repositories.study_plan_repo import StudyPlanRepo as Repo
from app.modules.education.repositories.curriculum_repo import CurriculumRepo

async def build(db,sid,year):
    day=today();classes=await Repo.classes(db,sid,year);classmap={c.id:c for c in classes};issues=[]
    enrolled=(await db.execute(select(Enrollment.school_class_id,Student.id).join(Student,(Student.id==Enrollment.student_id)&(Student.school_id==sid)).where(Enrollment.school_id==sid,Enrollment.school_class_id.in_(classmap),Enrollment.is_active.is_(True),Student.is_active.is_(True)))).all()
    allperiods=list((await db.scalars(select(Period).where(Period.school_id==sid,Period.academic_year_start==year,Period.is_cancelled.is_(False)).order_by(Period.id))).all())
    periods=[p for p in allperiods if p.starts_on<=day<=p.ends_on]
    homekeys={(p.school_class_id,p.student_id)for p in periods};regular=defaultdict(set);all_roster=defaultdict(set)
    for cid,student in enrolled:
        all_roster[cid].add(student)
        if(cid,student)not in homekeys:regular[cid].add(student)
    class_versions=select(Plan.version_id).where(Plan.school_id==sid,Plan.class_id.in_(classmap),Plan.status=='approved')
    home_versions=select(HomePlan.version_id).join(Period,(Period.id==HomePlan.period_id)&(Period.school_id==HomePlan.school_id)).where(HomePlan.school_id==sid,Period.academic_year_start==year,Period.is_cancelled.is_(False),HomePlan.status=='approved')
    versions={v.id:v for v in(await db.scalars(select(Version).where(Version.id.in_(class_versions)|Version.id.in_(home_versions)))).all()}
    allplans=list((await db.scalars(select(Plan).where(Plan.school_id==sid,Plan.class_id.in_(classmap)).order_by(Plan.class_id,Plan.revision.desc()))).all())
    plans=[]
    for p in allplans:
        if p.status!='approved':continue
        v=versions.get(p.version_id);c=classmap[p.class_id]
        from app.modules.education.helpers.study_plan_policy import applicable
        if not v or not applicable(v,c):issues.append(('rup_invalid_source',c.name));continue
        plans.append(p)
    byclass={p.class_id:p for p in plans};planmap={p.id:p for p in plans}
    pending=[c.name for c in classes if any(p.class_id==c.id and p.status=='draft'for p in allplans)]
    allocations=(await db.execute(select(Allocation,Norm).join(Norm,(Norm.id==Allocation.version_line_id)&(Norm.version_id==Allocation.version_id)).where(Allocation.plan_id.in_([p.id for p in plans])).order_by(Allocation.id))).all()
    courses=list((await db.scalars(select(Course).where(Course.plan_line_id.in_([a.id for a,n in allocations])).order_by(Course.id))).all());courseby=defaultdict(list)
    for c in courses:courseby[c.plan_line_id].append(c)
    offers,groups,members,roster,assignments=await CurriculumRepo.school_state(db,sid,year)
    offers={(o.school_class_id,o.subject_id):o for o in offers if o.is_active};activegroups=defaultdict(list);memberby=defaultdict(set)
    for g in groups:
        if g.is_active:activegroups[g.class_subject_id].append(g)
    for m in members:memberby[m.class_subject_id].add(m.student_id)
    sexmap=dict((await db.execute(select(Student.id,Student.sex).where(Student.school_id==sid,Student.id.in_({student for cid,student in enrolled})))).all())
    compositions={o.id:split_composition(o,activegroups[o.id],members,regular[cid],sexmap) for (cid,subject_id),o in offers.items() if o.split_enabled}

    from app.modules.education.services.foreign_language_service import mapping
    try:mapped=await mapping(db,sid,year)
    except ValueError:mapped={};issues.append(('home_missing_foreign',''))
    mapped_subjects={s.id:s for s in(await db.scalars(select(Subject).where(Subject.id.in_(set(mapped.values()))))).all()}if mapped else{}
    for c in classes:
        if (regular[c.id]or not all_roster[c.id])and c.id not in byclass:issues.append(('home_missing_class',c.name))
    subjects={s.id:s for s in (await db.scalars(select(Subject).where(Subject.id.in_({n.subject_id for a,n in allocations}|set(mapped.values()))))).all()}
    categories={c.id:c for c in (await db.scalars(select(SubjectCategory))).all()}
    classroom=[];curriculum=[];sources=[]
    for a,n in allocations:
        p=planmap[a.plan_id];c=classmap[p.class_id]
        if not a.weekly:continue
        offer=offers.get((c.id,mapped.get(n.subject_id,n.subject_id)))
        count=1
        if offer and offer.split_enabled and compositions.get(offer.id) is None:issues.append(('home_groups_check',c.name+' · '+n.name_ru))
        if not regular[c.id]and all_roster[c.id]:count=1
        elif not offer:issues.append(('home_groups_check',c.name+' · '+n.name_ru))
        elif offer.split_enabled:
            actual=activegroups[offer.id];count=offer.group_count
            if len(actual)!=count or {g.number for g in actual}!=set(range(1,count+1))or memberby[offer.id]!=regular[c.id]or(offer.partition_mode=='manual'and not offer.manual_confirmed):issues.append(('home_groups_check',c.name+' · '+n.name_ru))
        lines=courseby[a.id]if n.component=='variable'and courseby[a.id]else[a]
        for line in lines:
            if not line.weekly:continue
            actual=mapped_subjects.get(mapped.get(n.subject_id));name=getattr(line,'name',None)or a.course_name
            row=dict(class_id=c.id,class_name=c.name,language=c.instruction_language,track=c.education_track or'',subject_id=mapped.get(n.subject_id,n.subject_id),source_subject_id=n.subject_id,component=n.component,course=bool(name),course_id=(line.origin_course_id or line.id)if isinstance(line,Course)else None,offer_id=offer.id if offer else None,name_ru=name or((actual.name_ru or n.name_ru)if actual else n.name_ru),name_kk=name or((actual.name_kz or n.name_kk)if actual else n.name_kk),weekly=line.weekly,annual=line.annual,groups=count,extra_weekly=line.weekly*(count-1),teacher_weekly=line.weekly*count,teacher_annual=line.annual*count,plan_id=p.id,version_id=p.version_id)
            subject=subjects.get(n.subject_id);category=categories.get(subject.category_id)if subject else None
            row.update(split_kind='gender' if offer and offer.partition_mode=='gender' else 'locality',split_composition=compositions.get(offer.id) if offer else None,category_id=category.id if category else None,category_ru=category.name_ru if category else '',category_kk=category.name_kz if category else '',category_order=category.sort_order if category else 9999,subject_order=subject.sort_order if subject else 9999,norm_order=n.id)
            curriculum.append(row)
            # The matrix retains approved curriculum norms even when a class has only home pupils.
            # The current teaching load excludes such a classroom; unknown roster is flagged, not silently zeroed.
            if regular[c.id]or not all_roster[c.id]:classroom.append(row)
    for c in classes:
        if not any(cid==c.id for cid,student in enrolled):issues.append(('home_no_roster',c.name))
    for p in plans:
        v=versions[p.version_id];c=classmap[p.class_id]
        sources.append(dict(kind='classroom',class_name=c.name,student='',period_id=None,plan_id=p.id,plan_revision=p.revision,approved_at=p.approved_at,version_id=v.id,version_revision=v.revision,appendix=v.appendix,legal_reference=v.legal_reference,title_ru=v.title_ru,title_kk=v.title_kk,language=v.language,track=v.track,starts_on=None,ends_on=None))
    studentmap={s.id:s for s in(await db.scalars(select(Student).where(Student.school_id==sid,Student.id.in_([p.student_id for p in allperiods])))).all()}
    homeplans=list((await db.scalars(select(HomePlan).where(HomePlan.school_id==sid,HomePlan.period_id.in_([p.id for p in allperiods]),HomePlan.status=='approved'))).all());homeby={p.period_id:p for p in homeplans}
    rows=(await db.execute(select(HomeLine,Norm).join(Norm,(Norm.id==HomeLine.version_line_id)&(Norm.version_id==HomeLine.version_id)).where(HomeLine.plan_id.in_([p.id for p in homeplans])).order_by(HomeLine.id))).all();byplan=defaultdict(list)
    for row,n in rows:byplan[row.plan_id].append((row,n))
    home=[];enrollmentkeys=set(enrolled)
    for period in periods:
        c=classmap.get(period.school_class_id);student=studentmap.get(period.student_id)
        if not c or not student or(period.school_class_id,period.student_id)not in enrollmentkeys:issues.append(('home_missing_enrollment',str(period.id)));continue
        plan=homeby.get(period.id)
        if not plan:issues.append(('home_missing_plan',student.full_name));continue
        from app.modules.education.services.home_education_service import matches
        v=versions.get(plan.version_id)
        if not v or not matches(v,period,c):issues.append(('rup_invalid_source',student.full_name));continue
        sources.append(dict(kind='home',class_name=c.name,student=student.full_name,period_id=period.id,plan_id=plan.id,plan_revision=plan.revision,approved_at=plan.approved_at,version_id=v.id,version_revision=v.revision,appendix=v.appendix,legal_reference=v.legal_reference,title_ru=v.title_ru,title_kk=v.title_kk,language=v.language,track=v.track,starts_on=period.starts_on,ends_on=period.ends_on))
        for row,n in byplan[plan.id]:
            if row.weekly:home.append(dict(class_id=c.id,class_name=c.name,student_id=student.id,student=student.full_name,component=n.component,plan_id=plan.id,version_id=plan.version_id,period_id=period.id,version_line_id=n.id,name_ru=row.course_name or n.name_ru,name_kk=row.course_name or n.name_kk,weekly=row.weekly,annual=row.annual,starts_on=period.starts_on,ends_on=period.ends_on))
    home_register=[]
    for period in allperiods:
        plan=homeby.get(period.id);c=classmap.get(period.school_class_id);student=studentmap.get(period.student_id)
        if not plan or not c or not student:continue
        v=versions.get(plan.version_id)
        from app.modules.education.services.home_education_service import matches
        if not v or not matches(v,period,c):
            issues.append(('rup_invalid_source',student.full_name));continue
        included=period.starts_on<=day<=period.ends_on and(period.school_class_id,period.student_id)in enrollmentkeys
        if not any(s['kind']=='home'and s['period_id']==period.id for s in sources):
            sources.append(dict(kind='home',class_name=c.name,student=student.full_name,period_id=period.id,plan_id=plan.id,plan_revision=plan.revision,approved_at=plan.approved_at,version_id=v.id,version_revision=v.revision,appendix=v.appendix,legal_reference=v.legal_reference,title_ru=v.title_ru,title_kk=v.title_kk,language=v.language,track=v.track,starts_on=period.starts_on,ends_on=period.ends_on))
        for row,n in byplan[plan.id]:
            if row.weekly:home_register.append(dict(class_name=c.name,student=student.full_name,component=n.component,name_ru=row.course_name or n.name_ru,name_kk=row.course_name or n.name_kk,weekly=row.weekly,annual=row.annual,starts_on=period.starts_on,ends_on=period.ends_on,included=included,plan_id=plan.id,period_id=period.id))
    if not sources:issues.append(('rup_no_sources',''))
    totals=dict(class_weekly=sum((r['weekly']for r in classroom),Decimal(0)),split_weekly=sum((r['extra_weekly']for r in classroom),Decimal(0)),home_weekly=sum((r['weekly']for r in home),Decimal(0)))
    totals['teacher_weekly']=sum(totals.values(),Decimal(0))
    from app.modules.org.models import School
    school=await db.scalar(select(School).where(School.id==sid))
    annual_totals=dict(classroom=sum((r['annual']for r in classroom),Decimal(0)),extra=sum((r['annual']*(r['groups']-1)for r in classroom),Decimal(0)),home=sum((r['annual']for r in home),Decimal(0)))
    columns=[dict(id=c.id,name=c.name,grade=c.grade_level,language=c.instruction_language,track=c.education_track or'',pupils=len(all_roster[c.id]),regular_pupils=len(regular[c.id]),roster_known=bool(all_roster[c.id]),plan_id=byclass[c.id].id)for c in classes if c.id in byclass]
    # Export-only metadata; no rule generation, assignment or subgroup mutation here.
    from app.modules.education.services import grouping_policy_service as G
    rules={r.id:r for r in await CurriculumRepo.rules(db,include_scoped=True)}
    profile=await G.context(db,sid,year);policies=await G.policies(db,year,sid)
    grouping_rules=[]
    for (cid,subject_id),offer in offers.items():
        if cid not in byclass:continue
        rule=rules.get(offer.rule_id);subject=subjects.get(subject_id)
        if not rule or not subject:continue
        if not any(r['class_id']==cid and r['subject_id']==subject_id for r in curriculum):continue
        try:
            decision=G.resolve(rule,subject,profile,policies,rules,len(regular[cid]),offer,class_id=cid,school_id=sid)
            policy=next((p for p in policies if p.id==decision.policy_id),None)
            mode=decision.label
            threshold=(policy.urban_threshold if profile and profile.locality=='urban' else policy.rural_threshold)if policy and mode=='locality' else(policy.threshold if policy else rule.split_threshold)
            if mode=='locality' and policy is None:
                threshold=16 if profile and profile.school_kind=='small' else 24 if profile and profile.locality=='urban' else 20
            if mode=='whole' and not offer.split_enabled:continue
            grouping_rules.append(dict(class_name=classmap[cid].name,subject_ru=subject.name_ru or subject.name_kz,subject_kk=subject.name_kz,mode=mode,threshold=threshold,capacity=policy.max_group_size if policy else None,groups=policy.group_count if policy else 2,minimum=policy.min_group_count if policy else 1))
            if decision.count!=(offer.group_count if offer.split_enabled else 1):issues.append(('grouping_pending',classmap[cid].name+' · '+(subject.name_ru or subject.name_kz)))
        except ValueError:
            issues.append(('home_groups_check',classmap[cid].name+' · '+(subject.name_ru or subject.name_kz)))
    matrix=make_matrix(curriculum,columns)
    matrix_totals={c['id']:{key:sum((row['cells'].get(c['id'],{}).get(key,Decimal(0))for row in matrix),Decimal(0))for key in ['weekly','annual']}for c in columns}
    return dict(day=day,year=year,school_name=school.name if school else str(sid),school_id=sid,classroom=classroom,curriculum=curriculum,matrix=matrix,matrix_totals=matrix_totals,columns=columns,home=home,home_register=home_register,sources=sources,pending=pending,grouping_rules=grouping_rules,annual_totals=annual_totals,issues=list(dict.fromkeys(issues)),totals=totals)


def make_matrix(rows,columns):
    grouped={}
    for r in rows:
        # Subject identities and components remain distinct; school course names are separate rows.
        key=(r['component'],r['subject_id'],r['name_ru'].strip().casefold(),r['name_kk'].strip().casefold())
        entry=grouped.setdefault(key,dict(component=r['component'],subject_id=r['subject_id'],name_ru=r['name_ru'],name_kk=r['name_kk'],cells={}))
        cell=entry['cells'].setdefault(r['class_id'],dict(weekly=Decimal(0),annual=Decimal(0)))
        cell['weekly']+=r['weekly'];cell['annual']+=r['annual']
    return sorted(grouped.values(),key=lambda r:(r['component']!='invariant',r['name_ru'].casefold(),r['subject_id']))


def split_composition(offer,groups,members,regular,sexmap):
    """Read actual complete active membership; never fabricate a balanced partition."""
    if offer.partition_mode=='gender' and offer.group_count!=2:return None
    if offer.partition_mode=='manual' and not offer.manual_confirmed:return None
    groups=sorted((g for g in groups if g.is_active),key=lambda g:g.number)
    if len(groups)!=offer.group_count or [g.number for g in groups]!=list(range(1,offer.group_count+1)):return None
    allowed={g.id:g.number for g in groups};bygroup=defaultdict(set);seen=set()
    for m in members:
        if not m.is_active or m.class_subject_id!=offer.id:continue
        if m.subgroup_id not in allowed or m.student_id not in regular or m.student_id in seen:return None
        if offer.partition_mode=='gender' and sexmap.get(m.student_id)!=('male' if allowed[m.subgroup_id]==1 else 'female'):return None
        seen.add(m.student_id);bygroup[m.subgroup_id].add(m.student_id)
    if seen!=regular or any(not bygroup[g.id] for g in groups):return None
    return tuple(len(bygroup[g.id]) for g in groups)
