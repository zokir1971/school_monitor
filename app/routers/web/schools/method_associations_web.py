"""School administrators own method associations and their subject composition."""
from fastapi import APIRouter,Depends,Request,HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from starlette.responses import RedirectResponse
from app.db.session import get_db
from app.modules.users.deps import require_roles
from app.modules.users.enums import UserRole
from app.routers.web.web_common import templates
from app.routers.web.helpers.render import render,_normalize_user
from app.core.i18n import resolve_language
from app.modules.schools.school_mo_service import page,save,SchoolMOError
from app.modules.schools.school_mo_i18n import translator
from app.routers.web.education.class_curriculum_web import check_csrf,COOKIE
import secrets

router=APIRouter(prefix='/school-admin',tags=['School method associations'])

def scope(user):
    if not user.school_id:raise HTTPException(403)
    return user.school_id

async def show(request,db,user,error=None):
    sid=scope(user);tr=translator(resolve_language(request,user));data=await page(db,sid)
    token=request.cookies.get(COOKIE,'')
    if len(token)!=64:token=secrets.token_hex(32)
    response=render(templates,request,'school_admin/method_associations.html',dict(user=_normalize_user(user),mo_tr=tr,school_id=sid,csrf=token,**data,error=error,success=request.query_params.get('success')=='1'))
    response.set_cookie(COOKIE,token,httponly=True,samesite='lax',secure=request.url.scheme=='https',max_age=86400,path='/')
    response.headers['Cache-Control']='no-store';return response

@router.get('/method-associations',name='school_method_association_settings_page')
async def school_page(request:Request,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):return await show(request,db,user)

@router.post('/method-associations',name='school_method_association_settings_save')
async def school_save(request:Request,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    from types import SimpleNamespace
    actor=SimpleNamespace(**_normalize_user(user));sid=scope(user);uid=user.id
    form=await request.form(max_fields=3000,max_files=0);check_csrf(request,form)
    tr=translator(resolve_language(request,user))
    try:
        if any(len(form.getlist(k))!=1 for k in form if k!='subject_ids'):raise SchoolMOError('invalid')
        ids=[int(v)for v in form.getlist('subject_ids')]
        aid=int(form.get('association_id')or'0')or None
        if any(n<=0 for n in ids):raise SchoolMOError('invalid')
        await save(db,sid,uid,str(form.get('action')),aid,str(form.get('name')or''),form.get('is_active')=='yes',ids,str(form.get('version')or''))
        await db.commit()
    except (ValueError,IntegrityError)as exc:
        await db.rollback();message=tr(str(exc)if isinstance(exc,SchoolMOError)else'stale'if isinstance(exc,IntegrityError)else'invalid')
        return await show(request,db,actor,error=message)
    return RedirectResponse(str(request.url_for('school_method_association_settings_page'))+'?success=1',303)
