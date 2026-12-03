from io import BytesIO
from types import SimpleNamespace as NS
from fastapi import APIRouter,Depends,Request,HTTPException
from sqlalchemy import select,or_
from sqlalchemy.exc import IntegrityError
from starlette.responses import RedirectResponse,Response
from app.db.session import get_db
from sqlalchemy.ext.asyncio import AsyncSession
from app.modules.users.deps import require_roles
from app.modules.users.enums import UserRole
from app.modules.education.models import SchoolStudent as Student,SchoolStudentEnrollment as Enrollment,SchoolClass
from app.modules.education.models_home_education import HomeEducation as Period
from app.modules.education.services import home_education_service as Service
from app.modules.education.services.school_working_summary import build
from app.modules.education.services.study_plan_service import integer
from app.modules.education.helpers.study_plan_policy import StudyPlanError
from app.modules.education.helpers.study_plan_i18n import translator
from app.modules.education.repositories.study_plan_repo import StudyPlanRepo as Repo
from app.routers.web.education.class_curriculum_web import show,school_id,current_year
from app.routers.web.education.study_plan_web import submitted,language,location
router=APIRouter()

def valid_year(value):
    try:return integer(value,2000,2100)
    except StudyPlanError as exc:raise HTTPException(400)from exc


@router.get('/education/home-learning',name='school_home_education')
async def page(request:Request,academic_year_start:int|None=None,period_id:int|None=None,version_id:int|None=None,plan_id:int|None=None,q:str='',class_id:int|None=None,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    sid=school_id(user);year=valid_year(academic_year_start if academic_year_start is not None else current_year());lang=language(request,user)
    if len(q)>100:raise HTTPException(400)
    classes=await Repo.classes(db,sid,year)
    query=select(Student,Enrollment.school_class_id).join(Enrollment,(Enrollment.student_id==Student.id)&(Enrollment.school_id==Student.school_id)).join(SchoolClass,(SchoolClass.id==Enrollment.school_class_id)&(SchoolClass.school_id==Enrollment.school_id)).where(Student.school_id==sid,Student.is_active.is_(True),Enrollment.is_active.is_(True),SchoolClass.is_active.is_(True),SchoolClass.academic_year_start==year)
    if class_id:query=query.where(SchoolClass.id==class_id)
    if q:query=query.where(or_(Student.last_name.ilike('%'+q.replace('%','\\%').replace('_','\\_')+'%',escape='\\'),Student.first_name.ilike('%'+q.replace('%','\\%').replace('_','\\_')+'%',escape='\\')))
    students=(await db.execute(query.order_by(Student.last_name,Student.first_name,Student.id).limit(101))).all()
    periods=(await db.execute(select(Period,Student).join(Student,(Student.id==Period.student_id)&(Student.school_id==Period.school_id)).where(Period.school_id==sid,Period.academic_year_start==year).order_by(Period.starts_on.desc(),Period.id.desc()))).all()
    try:ctx=await Service.context(db,sid,year,period_id,version_id,plan_id)if period_id else None
    except StudyPlanError as exc:raise HTTPException(400,translator(lang)(str(exc)))from exc
    from app.modules.education.services.home_teacher_service import state as teacher_state
    home_teachers=await teacher_state(db,sid,year,period_id)if period_id else None
    if home_teachers and plan_id:home_teachers['editable']=False
    return show(request,user,'education/home_education.html',dict(tr=translator(lang),lang=lang,year=year,classes=classes,classmap={c.id:c for c in classes},students=students[:100],truncated=len(students)>100,periods=periods,ctx=ctx,home_teachers=home_teachers,q=q,class_id=class_id,message_key=request.query_params.get('notice','')))

@router.post('/education/home-learning',name='school_home_education_save')
async def save(request:Request,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    form=await submitted(request,user);sid=school_id(user);uid=user.id
    try:year=integer(form.get('academic_year_start'),2000,2100)
    except StudyPlanError as exc:raise HTTPException(400)from exc
    period=None;vid=None
    try:
        action=form.get('action')
        if action=='period':period=await Service.create_period(db,sid,year,uid,form);message='home_period_saved'
        elif action in {'close','cancel'}:
            period=integer(form.get('period_id'));await Service.change_period(db,sid,year,period,uid,form,action=='cancel');message='home_period_changed'
        elif action in {'save','approve'}:
            period=integer(form.get('period_id'));vid=integer(form.get('version_id'))
            pid,changed=await Service.save(db,sid,year,period,vid,uid,form,action=='approve');message='home_approved'if action=='approve'and changed else'home_saved'if changed else'group_nochanges'
        else:raise StudyPlanError('fields')
        await db.commit()
    except StudyPlanError as exc:await db.rollback();message=str(exc)
    except IntegrityError:await db.rollback();message='conflict'
    return RedirectResponse(location(request,'school_home_education',academic_year_start=year,period_id=period,version_id=vid,notice=message)+('#home-plan'if period else''),303)

@router.get('/education/working-plan',name='school_working_summary')
async def summary(request:Request,academic_year_start:int|None=None,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    year=valid_year(academic_year_start if academic_year_start is not None else current_year())
    return show(request,user,'education/school_working_summary.html',dict(tr=translator(language(request,user)),lang=language(request,user),report=await build(db,school_id(user),year),year=year))

@router.get('/education/working-plan.xlsx',name='school_working_summary_excel')
async def excel(request:Request,academic_year_start:int,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    from app.modules.education.exporters.school_working_plan_excel import export
    year=valid_year(academic_year_start);sid=school_id(user);lang=language(request,user)
    report=await build(db,sid,year)
    return Response(export(report,translator(lang),lang),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':f'attachment; filename="school_working_plan_{sid}_{year}.xlsx"','Cache-Control':'no-store'})
