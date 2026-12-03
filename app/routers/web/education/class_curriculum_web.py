from datetime import date
from time import perf_counter
import secrets
import re
from urllib.parse import urlencode
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from starlette.responses import RedirectResponse
from app.db.session import get_db
from app.modules.users.deps import require_roles
from app.modules.users.enums import UserRole
from app.modules.education.services.class_curriculum_service import ClassCurriculumService as Service
from app.modules.education.repositories.curriculum_repo import CurriculumRepo
from app.routers.web.helpers.render import render
from app.routers.web.web_common import templates

router = APIRouter(tags=['education-curriculum'])
COOKIE = 'class_curriculum_csrf'


def school_id(user):
    if not user.is_active or not user.school_id:
        raise HTTPException(403, 'Нужна привязка к школе.')
    return int(user.school_id)


def current_year():
    today = date.today()
    return today.year if today.month >= 9 else today.year - 1


def show(request, user, template, context):
    token = request.cookies.get(COOKIE, '')
    if len(token) != 64:
        token = secrets.token_hex(32)
    response = render(templates, request, template, dict(context, user=user, csrf=token))
    response.set_cookie(COOKIE, token, httponly=True, samesite='lax', secure=request.url.scheme == 'https', path='/',
                        max_age=86400)
    response.headers['Cache-Control'] = 'no-store'
    return response


def check_csrf(request, form):
    token = request.cookies.get(COOKIE, '')
    if len(token) != 64 or not secrets.compare_digest(token, str(form.get('csrf', ''))):
        raise HTTPException(403, 'Обновите страницу и повторите отправку.')


def number(form, key, default=None):
    value = form.get(key)
    if value in (None, '') and default is not None:
        return default
    try:
        return int(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f'Проверьте поле {key}.') from exc


async def school_view(request, user, db, year, error=None, notice=None, posted_assignments=None, posted_class_id=None):
    started=perf_counter()
    try:
        context = await Service.page(db, school_id(user), year)
        context.update(posted_assignments=posted_assignments or {},posted_class_id=posted_class_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    # POST /update can render this page on success or validation failure.
    # The language switch always returns to the reader, preserving the chosen year.
    query=[(k,v) for k,v in request.query_params.multi_items() if k!='academic_year_start']
    query.append(('academic_year_start',str(year)))
    read_url=request.url_for('school_class_subjects_page').path+'?'+urlencode(query)
    loaded=perf_counter()
    response=show(request, user, 'education/class_curriculum.html',
                dict(context, error=error, notice=notice, ui_return_url=read_url,
                     lazy_teacher_choices=request.query_params.get('teacher_choices')!='full'))
    rendered=perf_counter()
    response.headers['Server-Timing']=f'curriculum_data;dur={(loaded-started)*1000:.2f}, curriculum_render;dur={(rendered-loaded)*1000:.2f}'
    return response


@router.get('/planning/super/education/curriculum', name='super_curriculum_page')
async def reference_page(request:Request,user=Depends(require_roles(UserRole.SUPERUSER))):
    return RedirectResponse(request.url_for('super_subject_reference_list'),303)

@router.post('/planning/super/education/curriculum/save',name='super_curriculum_save')
async def reference_save(request:Request,user=Depends(require_roles(UserRole.SUPERUSER))):
    form=await request.form(max_fields=100,max_files=0);check_csrf(request,form)
    from app.modules.schools.school_mo_i18n import translator
    from app.core.i18n import resolve_language
    raise HTTPException(410,translator(resolve_language(request,user))('legacy_locked'))

@router.get('/education/class-subjects', name='school_class_subjects_page')
async def school_page(request: Request, academic_year_start: int | None = None, db: AsyncSession = Depends(get_db),
                      user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    return await school_view(request, user, db,
                             academic_year_start if academic_year_start is not None else current_year())


@router.post('/education/class-subjects/update', name='school_class_subjects_update')
async def school_update(request: Request, db: AsyncSession = Depends(get_db),
                        user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    form = await request.form(max_fields=5000,max_files=0)
    check_csrf(request, form)
    sid = school_id(user)
    year = current_year()
    posted_assignments={}
    posted_class_id=None
    try:
        year = number(form, 'academic_year_start')
        action = form.get('action')
        if action == 'language':
            c = await Service.set_language(db, sid, number(form, 'class_id'), str(form.get('language', '')))
            result = c
        elif action == 'sync':
            result = await Service.sync(db, sid, year)
        elif action == 'student_sex':
            from app.modules.education.services.gender_group_service import save
            posted_class_id=number(form,'class_id')
            selections={}
            for key,value in form.multi_items():
                if not key.startswith('sex_'):continue
                match=re.fullmatch(r'sex_([1-9][0-9]*)',key)
                if not match or int(match[1])in selections:raise ValueError('Некорректные данные учеников.')
                selections[int(match[1])]=str(value)
            result=await save(db,sid,year,posted_class_id,selections,str(form.get('roster_version')or''))
        elif action == 'manual_members':
            from app.modules.education.services.manual_group_service import save
            chosen_offer=await CurriculumRepo.offer(db,sid,number(form,'offer_id'))
            posted_class_id=chosen_offer.school_class_id if chosen_offer else None
            selected={}
            for key,value in form.multi_items():
                if not key.startswith('member_'):continue
                match=re.fullmatch(r'member_([1-9][0-9]*)',key)
                if not match or int(match[1])in selected:raise ValueError('Некорректный состав групп.')
                selected[int(match[1])]=int(value)if str(value).isdigit()else 0
            result=await save(db,sid,year,number(form,'offer_id'),number(form,'group_count'),selected,str(form.get('membership_version')or''))
        elif action == 'assign_class':
            posted_class_id=number(form,'class_id')
            selections={}
            course_selections={}
            for key,value in form.multi_items():
                if key.startswith('course_teacher_'):
                    match=re.fullmatch(r'course_teacher_([1-9][0-9]*)(?:_([1-9][0-9]*))?',key)
                    if not match:raise ValueError('Некорректное поле назначения.')
                    root_id=(int(match[1]),int(match[2]or 0))
                    if root_id in course_selections:raise ValueError('Повторяющееся поле назначения.')
                    posted_assignments[key]=str(value)
                    try:course_selections[root_id]=int(value)if str(value).strip()else None
                    except (ValueError,TypeError):raise ValueError('Проверьте выбранного учителя.')
                    continue
                if not key.startswith('teacher_'):continue
                match=re.fullmatch(r'teacher_([1-9][0-9]*)_(0|[1-9][0-9]*)',key)
                if not match:raise ValueError('Некорректное поле назначения.')
                slot=tuple(map(int,match.groups()))
                if slot in selections:raise ValueError('Повторяющееся поле назначения.')
                posted_assignments[key]=str(value)
                try:selections[slot]=int(value) if str(value).strip() else None
                except (ValueError,TypeError):raise ValueError('Проверьте выбранного учителя.')
            result=await Service.assign_class(db,sid,year,posted_class_id,selections,str(form.get('assignment_version') or ''),course_selections)
        elif action == 'assign':
            await Service.assign(db, sid, number(form, 'offer_id'), number(form, 'subgroup_id', 0) or None,
                                 number(form, 'staff_id'))
            result = dict(warnings=[])
        else:
            raise ValueError('Неизвестное действие.')
        await db.commit()
        notice = 'Сохранено.'
        if result['warnings']:
            notice += ' ' + ' '.join(result['warnings'])
        return await school_view(request, user, db, year, notice=notice,posted_class_id=posted_class_id)
    except (ValueError, IntegrityError) as exc:
        await db.rollback()
        await CurriculumRepo.refresh_actor(db, user)
        error = str(exc) if isinstance(exc, ValueError) else 'Конфликт данных. Обновите страницу и повторите.'
        if not 2000 <= year <= 2100:
            year = current_year()
        from app.modules.education.helpers.class_assignment import ClassAssignmentConflict
        if isinstance(exc,ClassAssignmentConflict):posted_assignments={}
        return await school_view(request, user, db, year, error=error,posted_assignments=posted_assignments,posted_class_id=posted_class_id)
