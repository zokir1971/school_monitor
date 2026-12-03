from __future__ import annotations

from typing import Annotated
from pydantic import BeforeValidator

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from starlette import status

from app.core.i18n import resolve_language
from app.core.schools_i18n import school_feedback
from app.db.session import get_db
from app.modules.org.repo import OrgRepo
from app.modules.org.school_navigation import clean_return,directory_return
from typing import Literal
from app.modules.users.deps import require_roles
from app.modules.users.enums import UserRole
from app.modules.users.models import User
from app.routers.web.helpers.render import render, _normalize_user
from app.routers.web.web_common import templates

def _empty_filter_to_none(value):
    # HTML GET forms submit unselected <option value=""> fields as empty strings.
    if isinstance(value, str) and not value.strip():
        return None
    return value


OptionalFilterId = Annotated[int | None, BeforeValidator(_empty_filter_to_none), Query()]


router = APIRouter(prefix="/schools", tags=["schools-web"])


# страница формирование школ
@router.get("/", name="schools_page", response_class=HTMLResponse)
async def schools_page(
    request: Request,
    region_id: OptionalFilterId = None,
    district_id: OptionalFilterId = None,
    settlement: str | None = Query(default=None),
    q: str | None = Query(default=None),
    governance_level: Literal["", "district", "region"] | None = Query(default=None),
    classification_year: OptionalFilterId = None,
    success: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.SUPERUSER)),
):
    regions = await OrgRepo.list_regions(db)

    districts = []
    if region_id is not None:
        districts = await OrgRepo.list_districts(db, region_id=region_id)

    settlements = []
    if district_id is not None:
        settlements = await OrgRepo.list_settlements(db, district_id=district_id)

    q = (q or "").strip() or None
    settlement = (settlement or "").strip() or None
    schools = []
    should_show_schools = bool(
        q or region_id is not None or district_id is not None or settlement or governance_level
    )
    language = resolve_language(request, user)
    search_labels = {
        "hint": "Введите название школы или выберите фильтры и нажмите «Применить». Населённый пункт выбирать необязательно.",
        "empty": "Школы по заданным условиям не найдены",
        "settlement": "Населённый пункт",
    } if language != "kk" else {
        "hint": "Мектеп атауын енгізіңіз немесе сүзгілерді таңдап, «Қолдану» түймесін басыңыз. Елді мекенді таңдау міндетті емес.",
        "empty": "Берілген шарттар бойынша мектептер табылмады",
        "settlement": "Елді мекен",
    }

    if should_show_schools:
        schools = await OrgRepo.list_schools(
            db,
            region_id=region_id,
            district_id=district_id,
            settlement=settlement,
            q=q,
            governance_level=governance_level or None,
        )

    from app.modules.org.school_classification import effective
    from app.modules.org.classification_i18n import translator
    from app.modules.education.services.grouping_policy_service import KINDS
    from app.routers.web.education.class_curriculum_web import current_year
    import secrets
    year=classification_year if classification_year is not None else current_year()
    if not 2000<=year<=2100:raise HTTPException(400)
    token=request.cookies.get('school_profiles_csrf','')
    if len(token)!=64:token=secrets.token_hex(32)
    response = templates.TemplateResponse(
        request,
        "admin/schools.html",
        {
            "user": user,
            "regions": regions,
            "districts": districts,
            "settlements": settlements,
            "schools": schools,
            "selected_region_id": region_id,
            "selected_district_id": district_id,
            "selected_settlement": settlement,
            "q": q,
            "selected_governance_level": governance_level or "",
            "success": success,
            "error": error,
            "should_show_schools": should_show_schools,
            "search_labels": search_labels,
            "school_list_return":directory_return(request,region_id=region_id,district_id=district_id,settlement=settlement,q=q,governance_level=governance_level,classification_year=year),
            "classification_year":year,"profile_csrf":token,"profile_kinds":KINDS,
            "profile_tr":translator(language),"school_profiles":await effective(db,[s.id for s in schools],year),
            "profile_preview":getattr(request.state,'profile_preview',None),
            "profile_form":getattr(request.state,'profile_form',{}),
            "profile_feedback":getattr(request.state,'profile_feedback',''),
        },
    )
    response.set_cookie('school_profiles_csrf',token,httponly=True,samesite='lax',secure=request.url.scheme=='https',max_age=86400,path='/')
    response.headers['Cache-Control']='no-store'
    return response


@router.post('/classification',name='school_classification_update',response_class=HTMLResponse)
async def school_classification_update(request:Request,db:AsyncSession=Depends(get_db),user:User=Depends(require_roles(UserRole.SUPERUSER))):
    import secrets,time
    from app.modules.org.school_classification import preview,apply,integer,ClassificationError
    from app.modules.org.classification_i18n import translator
    from types import SimpleNamespace
    actor=SimpleNamespace(**_normalize_user(user))
    tr=translator(resolve_language(request,user))
    form=await request.form(max_fields=20000,max_files=0)
    csrf=request.cookies.get('school_profiles_csrf','')
    if len(csrf)!=64 or not secrets.compare_digest(csrf,str(form.get('csrf',''))):raise HTTPException(403,tr('stale'))
    singular=[key for key in form if key!='profile_ids']
    if any(len(form.getlist(key))!=1 for key in singular):raise HTTPException(400,tr('invalid'))
    request.state.profile_form=form
    region=district=year=None
    try:
        region=integer(form.get('region_id'));district=integer(form.get('district_id'));year=integer(form.get('classification_year'),2000,2100)
        if form.get('action')=='preview':
            result=await preview(db,form)
            request.session['school_profiles_preview']={'fingerprint':result['fingerprint'],'user':user.id,'at':time.time()}
            request.state.profile_preview=result
        elif form.get('action')=='apply':
            saved=request.session.get('school_profiles_preview',{})
            if saved.get('user')!=user.id or time.time()-saved.get('at',0)>900 or saved.get('fingerprint')!=form.get('fingerprint'):raise ClassificationError('stale')
            if form.get('confirmed')!='yes':raise ClassificationError('confirm_required')
            result=await apply(db,form,user.id,saved['fingerprint']);await db.commit()
            request.session.pop('school_profiles_preview',None)
            request.state.profile_feedback=tr('saved')+' '+tr('changed')+': '+str(result['changed'])+'. '+tr('skipped')+': '+str(result['skipped'])+'.'
        else:raise ClassificationError('invalid')
    except (ClassificationError,IntegrityError)as exc:
        await db.rollback()
        request.session.pop('school_profiles_preview',None)
        request.state.profile_feedback=tr(str(exc)if isinstance(exc,ClassificationError)else'stale')
    return await schools_page(request,region_id=region,district_id=district,settlement=str(form.get('settlement')or'')or None,q=str(form.get('q')or'')or None,governance_level=str(form.get('governance_level')or'')if str(form.get('governance_level')or'')in ('','region','district')else'',classification_year=year,success=None,error=None,db=db,user=actor)


# Страница создания школы
@router.get("/create", name="school_create_page", response_class=HTMLResponse)
async def school_create_page(
    request: Request,
    region_id: OptionalFilterId = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.SUPERUSER)),
):
    regions = await OrgRepo.list_regions(db)

    if region_id:
        districts = await OrgRepo.list_districts(db, region_id=region_id)
    else:
        districts = []

    return render(
        templates,
        request,
        "admin/school_form.html",
        {
            "user": user,
            "page_title": "Добавить школу",
            "regions": regions,
            "districts": districts,
            "selected_region_id": region_id,
            "school": None,
            "error": None,
        },
    )


@router.post("/create", name="school_create")
async def school_create(
    request: Request,
    region_id: int = Form(...),
    district_id: int = Form(...),
    name: str = Form(...),
    address: str | None = Form(default=None),
    governance_level: Literal["district", "region"] = Form(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.SUPERUSER)),
):
    form_user = _normalize_user(user)
    try:
        school = await OrgRepo.create_school(
            db,
            district_id=district_id,
            name=name,
            address=address,
            region_id=region_id,
            governance_level=governance_level,
        )
    except (ValueError, IntegrityError) as exc:
        regions = await OrgRepo.list_regions(db)
        districts = await OrgRepo.list_districts(db, region_id=region_id)

        return render(
            templates,
            request,
            "admin/school_form.html",
            {
                "user": form_user,
                "page_title": "Добавить школу",
                "regions": regions,
                "districts": districts,
                "selected_region_id": region_id,
                "school": dict(name=name, address=address, district_id=district_id, governance_level=governance_level),
                "is_create": True,
                "error": (
                    str(exc)
                    if isinstance(exc, ValueError)
                    else "Не удалось выполнить действие. Проверьте данные школы и выбранные фильтры."
                ),
            },
            status_code=400,
        )

    return RedirectResponse(
        url=request.url_for("school_edit_page", school_id=school.id),
        status_code=status.HTTP_303_SEE_OTHER,
    )


# страница редактирование школ
@router.get("/{school_id}/edit", name="school_edit_page", response_class=HTMLResponse)
async def school_edit_page(
    school_id: int,
    request: Request,
    return_to: str | None = None,
    classification_year: OptionalFilterId = None,
    classification_notice: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.SUPERUSER)),
):
    school = await OrgRepo.get_school(db, school_id=school_id)
    if not school:
        raise HTTPException(
            status_code=404,
            detail=school_feedback("Школа не найдена", resolve_language(request)),
        )

    regions = await OrgRepo.list_regions(db)
    districts = await OrgRepo.list_districts(db, region_id=school.district.region_id)

    import secrets
    from app.modules.org.school_classification import effective,source_version
    from app.modules.org.classification_i18n import translator
    from app.modules.education.services.grouping_policy_service import KINDS
    from app.routers.web.education.class_curriculum_web import current_year
    year=classification_year if classification_year is not None else current_year()
    if not 2000<=year<=2100:raise HTTPException(400)
    profiles=await effective(db,[school_id],year)
    token=request.cookies.get('school_profiles_csrf','')
    if len(token)!=64:token=secrets.token_hex(32)
    response = render(
        templates,
        request,
        "admin/school_form.html",
        {
            "user": user,
            "page_title": "Редактировать школу",
            "regions": regions,
            "districts": districts,
            "selected_region_id": school.district.region_id,
            "school": school,
            "error": None,
            "school_return_to":clean_return(return_to),
            "profile_tr":translator(resolve_language(request,user)),"profile_kinds":KINDS,
            "classification_year":year,"school_profile":profiles.get(school_id),
            "profile_version":source_version(year,[school],profiles),"profile_csrf":token,
            "profile_notice":classification_notice if classification_notice in ('single_saved','stale','invalid')else None,
        },
    )
    response.set_cookie('school_profiles_csrf',token,httponly=True,samesite='lax',secure=request.url.scheme=='https',max_age=86400,path='/')
    response.headers['Cache-Control']='no-store'
    return response


@router.post('/{school_id}/classification',name='school_classification_edit_save')
async def school_classification_edit_save(school_id:int,request:Request,db:AsyncSession=Depends(get_db),user:User=Depends(require_roles(UserRole.SUPERUSER))):
    import secrets
    from app.modules.org.school_classification import apply,integer,ClassificationError
    from app.modules.org.classification_i18n import translator
    tr=translator(resolve_language(request,user));uid=user.id
    form=await request.form(max_fields=20,max_files=0)
    token=request.cookies.get('school_profiles_csrf','')
    if len(token)!=64 or not secrets.compare_digest(token,str(form.get('csrf',''))):raise HTTPException(403,tr('stale'))
    if any(len(form.getlist(key))!=1 for key in form):raise HTTPException(400,tr('invalid'))
    school=await OrgRepo.get_school(db,school_id=school_id)
    if not school:raise HTTPException(404)
    year=None
    try:
        year=integer(form.get('classification_year'),2000,2100)
        values=dict(region_id=str(school.district.region_id),district_id=str(school.district_id),classification_year=str(year),scope='selected',profile_ids=[str(school_id)],school_kind=str(form.get('school_kind')or''),locality=str(form.get('locality')or''),write_mode='replace')
        await apply(db,values,uid,str(form.get('profile_version')or''),source_only=True);await db.commit();notice='single_saved'
    except (ClassificationError,IntegrityError)as exc:
        await db.rollback();notice=str(exc)if isinstance(exc,ClassificationError)else'stale'
        if notice not in ('stale','invalid'):notice='stale'
    from urllib.parse import urlencode
    query={'classification_notice':notice,'return_to':clean_return(form.get('return_to'))}
    if year:query['classification_year']=year
    return RedirectResponse(str(request.url_for('school_edit_page',school_id=school_id))+'?'+urlencode(query)+'#school-profile-edit',303)


# Обработка редактирования
@router.post("/{school_id}/edit", name="school_update")
async def school_update(
    school_id: int,
    request: Request,
    region_id: int = Form(...),
    district_id: int = Form(...),
    name: str = Form(...),
    address: str | None = Form(default=None),
    return_to: str | None = Form(default=None),
    governance_level: Literal["district", "region"] = Form(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.SUPERUSER)),
):
    form_user = _normalize_user(user)
    school = await OrgRepo.get_school(db, school_id=school_id)
    if not school:
        raise HTTPException(
            status_code=404,
            detail=school_feedback("Школа не найдена", resolve_language(request)),
        )

    try:
        await OrgRepo.update_school(
            db,
            school=school,
            actor_user_id=user.id,
            district_id=district_id,
            name=name,
            address=address,
            region_id=region_id,
            governance_level=governance_level,
        )
    except (ValueError, IntegrityError) as exc:
        regions = await OrgRepo.list_regions(db)
        districts = await OrgRepo.list_districts(db, region_id=region_id)

        fake_school = dict(
            id=school_id, name=name, address=address, district_id=district_id, governance_level=governance_level
        )

        return render(
            templates,
            request,
            "admin/school_form.html",
            {
                "user": form_user,
                "page_title": "Редактировать школу",
                "regions": regions,
                "districts": districts,
                "selected_region_id": region_id,
                "school": fake_school,
                "school_return_to":clean_return(return_to),
                "error": (
                    str(exc)
                    if isinstance(exc, ValueError)
                    else "Не удалось выполнить действие. Проверьте данные школы и выбранные фильтры."
                ),
            },
            status_code=400,
        )

    return RedirectResponse(
        url=clean_return(return_to),
        status_code=status.HTTP_303_SEE_OTHER,
    )


# Удаления одной школы
@router.post("/{school_id}/delete", name="school_delete")
async def school_delete(
    school_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_roles(UserRole.SUPERUSER)),
):
    school = await OrgRepo.get_school(db, school_id=school_id)
    if not school:
        raise HTTPException(
            status_code=404,
            detail=school_feedback("Школа не найдена", resolve_language(request)),
        )

    language = resolve_language(request, _user)
    try:
        await OrgRepo.delete_school(db, school)
    except IntegrityError as exc:
        raise HTTPException(409, school_feedback(None, language)) from exc

    return RedirectResponse(
        url=request.url_for("schools_page"),
        status_code=status.HTTP_303_SEE_OTHER,
    )


# массивное удаления
@router.post("/delete-bulk", name="schools_delete_bulk")
async def schools_delete_bulk(
    request: Request,
    school_ids: list[int] = Form(default=[]),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_roles(UserRole.SUPERUSER)),
):
    language = resolve_language(request, _user)
    if school_ids:
        try:
            await OrgRepo.delete_schools_bulk(db, school_ids=school_ids)
        except IntegrityError as exc:
            raise HTTPException(409, school_feedback(None, language)) from exc

    return RedirectResponse(
        url=request.url_for("schools_page"),
        status_code=status.HTTP_303_SEE_OTHER,
    )
