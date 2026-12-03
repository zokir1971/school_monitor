from datetime import datetime,timezone,date
from sqlalchemy import select
from app.modules.education.models import SchoolClassSubject as Offer,SchoolClass,SchoolStudent,SchoolStudentEnrollment,SchoolSubjectSubgroup as Group,SchoolSubjectSubgroupMember as Member,SchoolClassSubjectTeacher as Teacher,CurriculumSubjectRule as Rule,Subject
from app.modules.education.repositories.school_scope_repo import SchoolScopeRepo
from app.modules.education.services.grouping_policy_service import context,policies,resolve,membership_version,error
from app.modules.education.services.version_curriculum_rules import reference_lock

async def save(db,school_id,year,offer_id,count,selections,expected):
    await SchoolScopeRepo.lock_import(db,school_id=school_id);await reference_lock(db)
    offer=await db.scalar(select(Offer).join(SchoolClass,(SchoolClass.id==Offer.school_class_id)&(SchoolClass.school_id==Offer.school_id)).where(Offer.id==offer_id,Offer.school_id==school_id,Offer.is_active.is_(True),SchoolClass.is_active.is_(True),SchoolClass.academic_year_start==year))
    if offer is None or offer.partition_mode!='manual':error('grouping_manual_stale')
    students=list((await db.scalars(select(SchoolStudent).join(SchoolStudentEnrollment,(SchoolStudentEnrollment.student_id==SchoolStudent.id)&(SchoolStudentEnrollment.school_id==SchoolStudent.school_id)).where(SchoolStudentEnrollment.school_id==school_id,SchoolStudentEnrollment.school_class_id==offer.school_class_id,SchoolStudentEnrollment.is_active.is_(True),SchoolStudent.is_active.is_(True)))).all())
    groups=list((await db.scalars(select(Group).where(Group.class_subject_id==offer.id,Group.school_id==school_id))).all())
    members=list((await db.scalars(select(Member).where(Member.class_subject_id==offer.id,Member.school_id==school_id,Member.is_active.is_(True)))).all())
    if expected!=membership_version(offer,groups,members,students):error('grouping_manual_stale')
    rule=await db.get(Rule,offer.rule_id);all_rules={rule.id:rule}
    source=offer.split_source_rule_id or rule.split_parent_rule_id
    if source:
        parent=await db.get(Rule,source)
        if parent:all_rules[parent.id]=parent
    decision=resolve(rule,await db.get(Subject,offer.subject_id),await context(db,school_id,year),await policies(db,year,school_id),all_rules,len(students),offer)
    if not decision.manual or decision.policy_id!=offer.manual_policy_id:error('grouping_manual_stale')
    if type(count)is not int or not decision.minimum<=count<=decision.limit or set(selections)!={s.id for s in students}or any(type(v)is not int or not 1<=v<=count for v in selections.values()):error('grouping_manual_invalid')
    if count>1 and set(selections.values())!=set(range(1,count+1)):error('grouping_manual_invalid')
    by_number={g.number:g for g in groups}
    if count>1:
        for n in range(1,count+1):
            if n not in by_number:
                g=Group(class_subject_id=offer.id,school_id=school_id,school_class_id=offer.school_class_id,subject_id=offer.subject_id,number=n,is_active=True);db.add(g);by_number[n]=g
    await db.flush()
    for n,g in by_number.items():g.is_active=count>1 and n<=count
    now=datetime.now(timezone.utc);kept=set()
    for member in members:
        group=by_number.get(selections.get(member.student_id))if count>1 else None
        if group and group.id==member.subgroup_id:kept.add(member.student_id)
        else:member.is_active=False;member.left_at=now
    await db.flush()
    if count>1:
        for sid,n in selections.items():
            if sid not in kept:db.add(Member(class_subject_id=offer.id,subgroup_id=by_number[n].id,school_id=school_id,student_id=sid,joined_at=now,is_active=True))
    offer.group_count=count;offer.split_enabled=count>1;offer.manual_group_count=count;offer.manual_confirmed=True;offer.partition_revision+=1
    assignments=list((await db.scalars(select(Teacher).where(Teacher.school_id==school_id,Teacher.school_class_id==offer.school_class_id,Teacher.subject_id==offer.subject_id,Teacher.is_active.is_(True)))).all())
    valid={g.id for g in by_number.values()if g.is_active}
    for a in assignments:
        if(count>1 and a.subgroup_id not in valid)or(count==1 and a.subgroup_id is not None):a.is_active=False;a.unassigned_at=date.today()
    await db.flush()
    from app.modules.education.services.course_teacher_service import sync
    await sync(db,school_id,year,assignments)
    return dict(warnings=[])
