from collections import defaultdict
from decimal import Decimal
from sqlalchemy import select
from app.modules.education.services.school_working_summary import build as school_plan
from app.modules.education.repositories.curriculum_repo import CurriculumRepo
from app.modules.education.models import SchoolClass
from app.modules.education.models_study_plans import SchoolCourseTeacher as CourseAssignment
from app.modules.education.models_home_education import HomeTeacherAssignment
from app.modules.staff.models_staff_school import SchoolStaffMember as Staff
KINDS=['ordinary','split','home'];BANDS=['1_4','5_9','10_11']

def band(grade):return '1_4'if 1<=grade<=4 else'5_9'if 5<=grade<=9 else'10_11'if 10<=grade<=11 else None

def empty():return {kind:{b:Decimal(0)for b in BANDS}for kind in KINDS}

async def build(db,sid,year):
    report=await school_plan(db,sid,year)
    staff={t.id:t for t in(await db.scalars(select(Staff).where(Staff.school_id==sid,Staff.is_active.is_(True)))).all()}
    classes={c.id:c for c in(await db.scalars(select(SchoolClass).where(SchoolClass.school_id==sid,SchoolClass.academic_year_start==year,SchoolClass.is_active.is_(True)))).all()}
    offers,groups,members,roster,assignments=await CurriculumRepo.school_state(db,sid,year)
    offers={o.id:o for o in offers if o.is_active};groupby=defaultdict(dict)
    for g in groups:
        if g.is_active:groupby[g.class_subject_id][g.number]=g.id
    ordinary=defaultdict(list)
    for a in assignments:
        if a.is_primary:ordinary[(a.school_class_id,a.subject_id,a.subgroup_id or 0)].append(a)
    courses=defaultdict(list)
    for a in(await db.scalars(select(CourseAssignment).where(CourseAssignment.school_id==sid,CourseAssignment.school_class_id.in_(classes),CourseAssignment.is_active.is_(True)))).all():courses[(a.course_id,a.subgroup_id or 0)].append(a)
    home=defaultdict(list)
    for a in(await db.scalars(select(HomeTeacherAssignment).where(HomeTeacherAssignment.school_id==sid,HomeTeacherAssignment.period_id.in_({r['period_id']for r in report['home']}),HomeTeacherAssignment.is_active.is_(True)))).all():home[(a.period_id,a.version_line_id)].append(a)
    detail=[];issues=list(report['issues'])
    def add(row,kind,subgroup,records,student=''):
        b=band(classes[row['class_id']].grade_level)
        teacher=staff.get(records[0].staff_member_id)if len(records)==1 else None
        if not b:teacher=None;issues.append(('tl_unknown_grade',row['class_name']))
        if not teacher:issues.append(('tl_unassigned',row['class_name']))
        detail.append(dict(staff_id=teacher.id if teacher else None,teacher=teacher.full_name if teacher else'',kind=kind,band=b,class_name=row['class_name'],student=student,subject_ru=row['name_ru'],subject_kk=row['name_kk'],subgroup=subgroup,weekly=row['weekly'],plan_id=row['plan_id']))
    for row in report['classroom']:
        offer=offers.get(row['offer_id']);split=bool(offer and offer.split_enabled)
        for number in range(1,row['groups']+1):
            gid=groupby[offer.id].get(number)if split else 0
            records=[]
            if not split or gid:
                records=courses.get((row['course_id'],gid or 0),[])if row['course_id']else ordinary.get((row['class_id'],row['subject_id'],gid or 0),[])
            add(row,'split'if split else'ordinary',number if split else None,records)
    for row in report['home']:add(row,'home',None,home.get((row['period_id'],row['version_line_id']),[]),row['student'])
    totals={};unassigned=empty();unassigned_other=Decimal(0)
    for d in detail:
        if d['staff_id'] is None:
            if d['band']:unassigned[d['kind']][d['band']]+=d['weekly']
            else:unassigned_other+=d['weekly']
            continue
        item=totals.setdefault(d['staff_id'],dict(id=d['staff_id'],name=d['teacher'],hours=empty()))
        item['hours'][d['kind']][d['band']]+=d['weekly']
    teachers=sorted(totals.values(),key=lambda t:(t['name'].casefold(),t['id']))
    for t in teachers:t['subtotals']={kind:sum(t['hours'][kind].values(),Decimal(0))for kind in KINDS};t['total']=sum(t['subtotals'].values(),Decimal(0))
    assigned=sum((t['total']for t in teachers),Decimal(0));missing=sum((sum(v.values(),Decimal(0))for v in unassigned.values()),unassigned_other)
    if assigned+missing!=report['totals']['teacher_weekly']:issues.append(('tl_reconcile',''))
    return dict(year=year,day=report['day'],school_name=report['school_name'],school_id=sid,teachers=teachers,detail=detail,issues=list(dict.fromkeys(issues)),assigned=assigned,unassigned=unassigned,unassigned_other=unassigned_other,missing=missing,expected=report['totals']['teacher_weekly'],kinds=KINDS,bands=BANDS)
