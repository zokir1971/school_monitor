"""Course slots belong to current approved school plans; ordinary subject slots stay separate."""
from dataclasses import dataclass,replace
from datetime import datetime,timezone,date
from sqlalchemy import select,func
from sqlalchemy.orm import aliased
from app.modules.education.models_study_plans import SchoolStudyPlan as Plan,SchoolStudyPlanLine as Allocation,CurriculumVersionLine as Norm,SchoolStudyPlanCourse as Course,SchoolCourseTeacher as Assignment
from app.modules.education.models import SchoolClass,SchoolClassSubject as Offer,SchoolSubjectSubgroup as Group
from app.core.ui_locale_context import ui_locale

def fail(ru,kk):raise ValueError(kk if ui_locale.get()=='kk'else ru)

@dataclass
class CourseSlot:
    id:int
    source_id:int
    plan_id:int
    class_id:int
    subject_id:int
    name:str
    weekly:object
    annual:object
    assignment:object=None
    subgroup_id:int|None=None
    subgroup_number:int|None=None
    @property
    def key(self):return(self.id,self.subgroup_id or 0)

async def state(db,school_id,year,class_id=None):
    contexts=[Plan.school_id==school_id,Plan.status=='approved',SchoolClass.school_id==school_id,SchoolClass.academic_year_start==year,SchoolClass.is_active.is_(True)]
    if class_id is not None:contexts.append(Plan.class_id==class_id)
    root=aliased(Course);root_line=aliased(Allocation);root_plan=aliased(Plan)
    q=(select(Course,Norm.subject_id,Plan.class_id,Plan.id)
       .join(Allocation,Allocation.id==Course.plan_line_id)
       .join(Plan,(Plan.id==Allocation.plan_id)&(Plan.version_id==Allocation.version_id))
       .join(SchoolClass,(SchoolClass.id==Plan.class_id)&(SchoolClass.school_id==Plan.school_id))
       .join(Norm,(Norm.id==Allocation.version_line_id)&(Norm.version_id==Allocation.version_id))
       .join(root,root.id==func.coalesce(Course.origin_course_id,Course.id))
       .join(root_line,root_line.id==root.plan_line_id).join(root_plan,root_plan.id==root_line.plan_id)
       .where(*contexts,Norm.component=='variable',Allocation.weekly>0,Course.weekly>0,
              root_plan.school_id==school_id,root_plan.class_id==Plan.class_id).order_by(Plan.class_id,Course.id))
    slots=[CourseSlot(c.origin_course_id or c.id,c.id,pid,cid,sid,c.name,c.weekly,c.annual)for c,sid,cid,pid in(await db.execute(q)).all()]
    # Subjects with an invariant part or an unexpanded variable line still need a normal teacher slot.
    has_courses=select(Course.id).where(Course.plan_line_id==Allocation.id,Course.weekly>0).exists()
    base_q=(select(Plan.class_id,Norm.subject_id).join(Allocation,(Allocation.plan_id==Plan.id)&(Allocation.version_id==Plan.version_id))
        .join(Norm,(Norm.id==Allocation.version_line_id)&(Norm.version_id==Allocation.version_id))
        .join(SchoolClass,(SchoolClass.id==Plan.class_id)&(SchoolClass.school_id==Plan.school_id))
        .where(*contexts,Allocation.weekly>0,(Norm.component=='invariant')|~has_courses))
    base=set((await db.execute(base_q)).all())if slots else set()
    class_ids=select(SchoolClass.id).where(SchoolClass.school_id==school_id,SchoolClass.academic_year_start==year)
    aq=select(Assignment).where(Assignment.school_id==school_id,Assignment.school_class_id.in_(class_ids),Assignment.is_active.is_(True))
    if class_id is not None:aq=aq.where(Assignment.school_class_id==class_id)
    assignments=list((await db.scalars(aq)).all())
    from app.modules.education.services.foreign_language_service import mapping
    mapped=await mapping(db,school_id,year)
    for slot in slots:slot.subject_id=mapped.get(slot.subject_id,slot.subject_id)
    base={(cid,mapped.get(sid,sid))for cid,sid in base}
    course_only={(s.class_id,s.subject_id)for s in slots}-base
    offer_q=select(Offer).where(Offer.school_id==school_id,Offer.school_class_id.in_(class_ids),Offer.is_active.is_(True))
    group_q=select(Group).where(Group.school_id==school_id,Group.school_class_id.in_(class_ids),Group.is_active.is_(True))
    if class_id is not None:offer_q=offer_q.where(Offer.school_class_id==class_id);group_q=group_q.where(Group.school_class_id==class_id)
    offers={(o.school_class_id,o.subject_id):o for o in(await db.scalars(offer_q)).all()}if slots else{}
    groups_by_offer={}
    if slots:
        for group in(await db.scalars(group_q)).all():groups_by_offer.setdefault(group.class_subject_id,[]).append(group)
    expanded=[]
    for slot in slots:
        offer=offers.get((slot.class_id,slot.subject_id))
        if offer and offer.split_enabled:
            for group in sorted(groups_by_offer.get(offer.id,[]),key=lambda g:g.number):expanded.append(replace(slot,subgroup_id=group.id,subgroup_number=group.number))
        else:expanded.append(slot)
    slots=expanded;by_id={(a.course_id,a.subgroup_id or 0):a for a in assignments}
    for slot in slots:slot.assignment=by_id.get(slot.key)
    return slots,assignments,course_only

def fingerprint(slots,assignments):
    return dict(courses=sorted((s.id,s.source_id,s.plan_id,s.class_id,s.subject_id,s.name,str(s.weekly),str(s.annual),s.subgroup_id or 0)for s in slots),
        teachers=sorted((a.id,a.course_id,a.subgroup_id or 0,a.staff_member_id)for a in assignments if a.is_active))

def validate(slots,selections,teachers):
    if set(selections)!={s.key for s in slots}:fail('Список курсов изменился. Обновите страницу назначения учителей.','Курстар тізімі өзгерді. Мұғалімдерді тағайындау бетін жаңартыңыз.')
    if any(not value for value in selections.values()):fail('Выберите учителя для каждого курса.','Әр курс үшін мұғалімді таңдаңыз.')
    if any(value not in teachers for value in selections.values()):fail('Выбран неактивный сотрудник или сотрудник другой школы.','Белсенді емес немесе басқа мектептің қызметкері таңдалған.')

async def assign(db,school_id,class_id,slots,selections,teachers):
    now=datetime.now(timezone.utc);created=[];changed=0
    for slot in slots:
        staff_id=selections[slot.key];old=slot.assignment
        if old and old.staff_member_id==staff_id:continue
        if old:old.is_active=False;old.unassigned_at=now
        created.append(Assignment(course_id=slot.id,subgroup_id=slot.subgroup_id,school_id=school_id,school_class_id=class_id,staff_member_id=staff_id,
            teacher_name_snapshot=teachers[staff_id].full_name,is_active=True,assigned_at=now));changed+=1
    await db.flush();db.add_all(created);await db.flush();return changed

async def sync(db,school_id,year,ordinary_assignments,reset_subjects=None):
    slots,assignments,course_only=await state(db,school_id,year)
    reset_keys={s.key for s in slots if (s.class_id,s.subject_id)in (reset_subjects or set())}
    valid={s.key for s in slots};now=datetime.now(timezone.utc)
    for a in assignments:
        if (a.course_id,a.subgroup_id or 0)not in valid or (a.course_id,a.subgroup_id or 0)in reset_keys:a.is_active=False;a.unassigned_at=now
    # Retain history of a former generic assignment, without treating it as a course assignment.
    for a in ordinary_assignments:
        if a.is_active and (a.school_class_id,a.subject_id)in course_only:a.is_active=False;a.unassigned_at=date.today()
    await db.flush()
