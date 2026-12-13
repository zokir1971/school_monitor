"""School-owned reset and superuser-only archive deletion."""
from fastapi import APIRouter, Request, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse
from app.db.session import get_db
from app.modules.users.deps import get_current_user
from app.core.i18n import resolve_language
from app.core import import_guard275 as guard
from app.routers.web.web_common import templates
from app.modules.planning.services import data_maintenance_service as Service
from app.modules.planning.services.data_maintenance_policy import MaintenanceError, confirmation
from app.modules.planning.data_maintenance_i18n import translator

router=APIRouter(prefix='/planning/data',tags=['Planning.DataMaintenance'])
COOKIE='planning_data_csrf'

def local_time(value):
    from zoneinfo import ZoneInfo
    return value.astimezone(ZoneInfo('Asia/Qyzylorda')).strftime('%d.%m.%Y %H:%M') if value else ''

def kind_for(user):
    return 'archive_delete' if getattr(user.role,'value',user.role)=='superuser' and not getattr(user,'school_id',None) else 'school_reset'

def response(request,user,template,data,status=200):
    lang=resolve_language(request,user)
    csrf=guard.csrf_token(request,COOKIE)
    response=templates.TemplateResponse(template,dict(request=request,user=user,tr=translator(lang),lang=lang,csrf=csrf,when=local_time,**data),status_code=status)
    response.set_cookie(COOKIE,csrf,httponly=True,samesite='strict',secure=request.url.scheme=='https',path='/planning/data',max_age=guard.TTL)
    response.headers['Cache-Control']='no-store'
    return response

def check_form(request,form):
    guard.check_csrf(request,form,COOKIE)
    if any(len(form.getlist(k))!=1 for k in form if k!='plan_ids'):
        raise HTTPException(400)

async def view(request,user,db,kind,error=None,status=200):
    plans=[];history=[];allowed=True
    try:
        plans=await Service.choices(db,user.id,kind,school_id=user.school_id)
        if kind=='archive_delete':
            history=[dict(r)for r in (await db.execute(text('SELECT * FROM planning_data_operations ORDER BY created_at DESC LIMIT 30'))).mappings()]
        else:
            history=[dict(r)for r in (await db.execute(text('SELECT * FROM planning_data_operations WHERE actor_user_id=:id ORDER BY created_at DESC LIMIT 20'),{'id':user.id})).mappings()]
    except MaintenanceError as exc:
        error=str(exc);allowed=False;status=403
    years=sorted({p['academic_year'] for p in plans},reverse=True)
    selected=request.query_params.get('year') or ('all' if kind=='archive_delete' else years[0] if years else '')
    query=request.query_params.get('q','').strip()[:120]
    visible=[p for p in plans if (selected=='all' or p['academic_year']==selected) and (not query or query.casefold()in p['school_name'].casefold())]
    return response(request,user,'planning/data_maintenance/index.html',dict(kind=kind,allowed=allowed,error=error,plans=visible[:300],history=history,years=years,year=selected,q=query),status)

@router.get('/school',name='school_planning_reset')
async def school_page(request:Request,db:AsyncSession=Depends(get_db),user=Depends(get_current_user)):
    return await view(request,user,db,'school_reset')

@router.get('/archives',name='super_planning_archive_cleanup')
async def archives_page(request:Request,db:AsyncSession=Depends(get_db),user=Depends(get_current_user)):
    return await view(request,user,db,'archive_delete')

@router.post('/preview',name='planning_data_preview')
async def preview(request:Request,db:AsyncSession=Depends(get_db),user=Depends(get_current_user)):
    form=await request.form();check_form(request,form)
    kind=str(form.get('kind',''))
    try:
        selected=None
        if kind=='archive_delete' and form.get('selection')=='selected':
            selected=[int(v)for v in form.getlist('plan_ids')]
        elif kind=='archive_delete' and form.get('selection')!='all':raise MaintenanceError('invalid')
        oid=await Service.create(db,user.id,kind,str(form.get('year','')),selected,school_id=user.school_id)
        await db.commit()
    except (MaintenanceError,ValueError)as exc:
        await db.rollback()
        code=str(exc)if isinstance(exc,MaintenanceError)else 'invalid'
        return await view(request,user,db,kind_for(user),code,400)
    return RedirectResponse('/planning/data/operations/'+oid,303)

@router.get('/operations/{oid}',name='planning_data_operation')
async def operation(request:Request,oid:str,db:AsyncSession=Depends(get_db),user=Depends(get_current_user)):
    try:
        op=await Service.load(db,user.id,oid,allow_super_read=True)
        if getattr(request.state,'school_support',None) and op['school_id'] not in (None,user.school_id):raise MaintenanceError('forbidden')
    except MaintenanceError as exc:raise HTTPException(403,translator(resolve_language(request,user))(str(exc)))from exc
    return response(request,user,'planning/data_maintenance/operation.html',dict(op=op,error=None,phrase=confirmation(op['kind'],op['academic_year'],resolve_language(request,user),op['month'])))

@router.post('/operations/{oid}/confirm',name='planning_data_confirm')
async def confirm(request:Request,oid:str,db:AsyncSession=Depends(get_db),user=Depends(get_current_user)):
    if getattr(request.state,'school_support',None):
        checked=await Service.load(db,user.id,oid)
        if checked['school_id'] != user.school_id:raise HTTPException(403)
    form=await request.form();check_form(request,form)
    try:
        if form.get('confirmed')!='yes':raise MaintenanceError('phrase')
        await Service.confirm(db,user.id,oid,str(form.get('password','')),str(form.get('phrase','')),resolve_language(request,user))
        await db.commit()
    except MaintenanceError as exc:
        await db.rollback()
        try:op=await Service.load(db,user.id,oid)
        except MaintenanceError:raise HTTPException(403)from exc
        return response(request,user,'planning/data_maintenance/operation.html',dict(op=op,error=str(exc),phrase=confirmation(op['kind'],op['academic_year'],resolve_language(request,user),op['month'])),400)
    return RedirectResponse('/planning/data/operations/'+oid,303)

@router.get('/operations/{oid}/status',name='planning_data_status')
async def status(request:Request,oid:str,db:AsyncSession=Depends(get_db),user=Depends(get_current_user)):
    from starlette.responses import JSONResponse
    try:
        op=await Service.load(db,user.id,oid,allow_super_read=True)
        if getattr(request.state,'school_support',None) and op['school_id'] not in (None,user.school_id):raise MaintenanceError('forbidden')
    except MaintenanceError:raise HTTPException(403)
    tr=translator(resolve_language(request,user))
    return JSONResponse(dict(state=op['state'],label=tr('expired_state' if op['state']=='expired' else op['state']),
        done=op['done'],failed=op['failed'],items=[dict(id=i['id'],label=tr(i['state']))for i in op['items']]),headers={'Cache-Control':'no-store'})

@router.get('/month/{mid}',name='school_monthly_reset')
async def month_page(request:Request,mid:int,db:AsyncSession=Depends(get_db),user=Depends(get_current_user)):
    try:chosen=await Service.month_choice(db,user.id,mid,school_id=user.school_id)
    except MaintenanceError as exc:raise HTTPException(403,translator(resolve_language(request,user))(str(exc)))from exc
    return response(request,user,'planning/data_maintenance/month.html',dict(chosen=chosen,error=None))

@router.post('/month/{mid}/preview',name='school_monthly_reset_preview')
async def month_preview(request:Request,mid:int,db:AsyncSession=Depends(get_db),user=Depends(get_current_user)):
    form=await request.form();check_form(request,form)
    try:
        oid=await Service.create_month(db,user.id,mid,school_id=user.school_id)
        await db.commit()
    except MaintenanceError as exc:
        await db.rollback()
        raise HTTPException(403,translator(resolve_language(request,user))(str(exc)))from exc
    return RedirectResponse('/planning/data/operations/'+oid,303)
