from io import BytesIO
from fastapi import APIRouter,Request,Depends,HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response,RedirectResponse
from sqlalchemy.exc import IntegrityError
from app.db.session import get_db
from app.modules.users.deps import require_roles
from app.modules.users.enums import UserRole
from app.routers.web.education.class_curriculum_web import show,school_id,current_year
from app.routers.web.education.study_plan_web import submitted,language,location
from app.routers.web.education.home_education_web import valid_year
from app.modules.education.services.teacher_weekly_load import build,KINDS,BANDS
from app.modules.education.services.home_teacher_service import assign
from app.modules.education.services.study_plan_service import integer
from app.modules.education.helpers.study_plan_policy import StudyPlanError
from app.modules.education.helpers.study_plan_i18n import translator
router=APIRouter()

@router.get('/education/teacher-weekly-load',name='school_teacher_weekly_load')
async def page(request:Request,academic_year_start:int|None=None,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    year=valid_year(academic_year_start if academic_year_start is not None else current_year());lang=language(request,user)
    return show(request,user,'education/teacher_weekly_load.html',dict(tr=translator(lang),lang=lang,year=year,report=await build(db,school_id(user),year)))

@router.get('/education/teacher-weekly-load.xlsx',name='school_teacher_weekly_load_excel')
async def excel(request:Request,academic_year_start:int,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    from openpyxl import Workbook
    from openpyxl.styles import Font,PatternFill,Alignment
    from openpyxl.utils import get_column_letter
    from app.modules.education.exporters.school_working_plan_excel import safe
    year=valid_year(academic_year_start);sid=school_id(user);lang=language(request,user);tr=translator(lang);report=await build(db,sid,year)
    wb=Workbook();s=wb.active;s.title=tr('tl_sheet')
    s.append([safe(report['school_name'])]);s.append([tr('tl_title')+' · '+str(year)+'–'+str(year+1)]);s.append([tr('home_asof'),report['day']]);s.append([tr('home_draft')if report['issues']else tr('home_checked')]);s.append([tr('tl_formula')])
    s.append([tr('tl_teacher')]+[tr('tl_'+kind)+' · '+tr('tl_band_'+band)for kind in KINDS for band in BANDS]+[tr('total')])
    for t in report['teachers']:s.append([safe(t['name'])]+[t['hours'][kind][band]for kind in KINDS for band in BANDS]+[t['total']])
    s.append([tr('tl_unassigned')]+[report['unassigned'][kind][band]for kind in KINDS for band in BANDS]+[report['missing']])
    s.append([tr('tl_expected')]+[None]*9+[report['expected']]);s.freeze_panes='B7';s.auto_filter.ref=f'A6:K{max(6,s.max_row-2)}';s.print_title_rows='1:6'
    detail=wb.create_sheet(tr('tl_details'));detail.append([tr('tl_teacher'),tr('home_delivery'),tr('tl_band'),tr('class'),tr('home_student'),tr('subject'),tr('tl_group'),tr('weekly')])
    for d in report['detail']:detail.append([safe(d['teacher']or tr('tl_unassigned')),tr('tl_'+d['kind']),tr('tl_band_'+d['band'])if d['band']else'—',safe(d['class_name']),safe(d['student']),safe(d['subject_ru'if lang=='ru'else'subject_kk']),d['subgroup']or'—',d['weekly']])
    detail.freeze_panes='A2';detail.auto_filter.ref=detail.dimensions
    checks=wb.create_sheet(tr('home_sheet_checks'));checks.append([tr('status'),tr('rup_detail')]);checks.append([tr('tl_formula'),tr('tl_help')])
    for key,value in report['issues']:checks.append([tr(key),safe(value)])
    for sheet in wb:
        header=6 if sheet==s else 1
        for c in sheet[header]:c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='2457EF')
        for col in range(1,sheet.max_column+1):sheet.column_dimensions[get_column_letter(col)].width=38 if col==1 else 22
        for row in sheet:
            for c in row:c.alignment=Alignment(vertical='center',wrap_text=True);c.number_format='0.00'if c.data_type=='n'else c.number_format
        sheet.page_setup.orientation='landscape';sheet.sheet_properties.pageSetUpPr.fitToPage=True;sheet.page_setup.fitToWidth=1;sheet.page_setup.fitToHeight=0
    out=BytesIO();wb.save(out)
    return Response(out.getvalue(),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':f'attachment; filename="teacher_weekly_load_{sid}_{year}.xlsx"','Cache-Control':'no-store'})

@router.post('/education/home-learning/teachers',name='school_home_teachers_save')
async def save_home_teachers(request:Request,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    form=await submitted(request,user);sid=school_id(user);uid=user.id
    try:year=valid_year(form.get('academic_year_start'));period=integer(form.get('period_id'))
    except StudyPlanError as exc:raise HTTPException(400)from exc
    try:
        choices={integer(k.removeprefix('teacher_')):integer(v or'0',0)for k,v in form.items()if k.startswith('teacher_')}
        await assign(db,sid,year,period,uid,choices,str(form.get('assignment_snapshot','')));await db.commit();message='tl_home_saved'
    except StudyPlanError as exc:await db.rollback();message=str(exc)
    except IntegrityError:await db.rollback();message='conflict'
    return RedirectResponse(location(request,'school_home_education',academic_year_start=year,period_id=period,notice=message)+'#home-teachers',303)
