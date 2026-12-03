from fastapi import APIRouter,Request,Depends,HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from starlette.responses import RedirectResponse
from app.db.session import get_db
from app.core import import_guard275 as guard
from app.core.i18n import resolve_language
from app.modules.users.deps import require_roles
from app.modules.users.enums import UserRole
from app.modules.users.services import school_admin_access as Service
from app.modules.users.school_admin_access_i18n import translator
from app.routers.web.web_common import templates
router=APIRouter()
ROLES=(UserRole.SCHOOL_ADMIN,UserRole.DISTRICT_ADMIN,UserRole.REGION_ADMIN)

def school(user,provided):
    sid=user.school_id if user.role==UserRole.SCHOOL_ADMIN else (provided if provided is not None else getattr(user,'school_id',None))
    if type(sid)is not int or sid<=0:raise HTTPException(400)
    return sid

@router.get('/staff/school/admin-access',name='school_admin_access_page')
async def page(request:Request,school_id:int|None=None,member_id:int|None=None,db:AsyncSession=Depends(get_db),user=Depends(require_roles(*ROLES))):
    sid=school(user,school_id);tr=translator(resolve_language(request,user))
    try:data=await Service.state(db,user.id,sid)
    except Service.AccessError as exc:raise HTTPException(403,tr(str(exc)))from exc
    token=guard.csrf_token(request,'school_admin_access_csrf')
    response=templates.TemplateResponse('staff/members/admin_access.html',dict(request=request,user=user,tr=tr,data=data,csrf=token,member_id=member_id,notice=request.query_params.get('notice','')))
    response.set_cookie('school_admin_access_csrf',token,httponly=True,samesite='lax',secure=request.url.scheme=='https',path='/staff/school/admin-access',max_age=guard.TTL)
    response.headers['Cache-Control']='no-store';return response

@router.post('/staff/school/admin-access',name='school_admin_access_change')
async def save(request:Request,db:AsyncSession=Depends(get_db),user=Depends(require_roles(*ROLES))):
    form=await request.form();guard.check_csrf(request,form,'school_admin_access_csrf')
    if any(len(form.getlist(k))!=1 for k in form):raise HTTPException(400)
    try:sid=school(user,int(form.get('school_id','0')));uid=int(form.get('target_user_id','0'))
    except ValueError as exc:raise HTTPException(400)from exc
    if form.get('confirmed')!='yes':raise HTTPException(400)
    try:
        after=await Service.change(db,user.id,sid,uid,str(form.get('action','')),str(form.get('revision','')),str(form.get('return_role','')))
        await db.commit()
        if user.id==uid and after!='school_admin':return RedirectResponse('/dashboards',303)
        notice='saved'
    except Service.AccessError as exc:
        await db.rollback()
        if str(exc)=='forbidden':raise HTTPException(403)
        notice=str(exc)
    except IntegrityError:
        await db.rollback();notice='stale'
    return RedirectResponse('/staff/school/admin-access?school_id='+str(sid)+'&notice='+notice,303)
