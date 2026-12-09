"""Bulk overview and individual monthly limits; only platform superusers."""
import secrets
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select, func, or_, and_
from app.modules.users.deps import get_db, require_roles
from app.modules.users.enums import UserRole
from app.modules.users.models import User
from app.modules.assessment.models_ai_usage import AIGenerationUsage as Usage, UserAIMonthlyLimit as Limit
from app.modules.assessment.services import ai_monthly_quota as quota
from app.routers.web.helpers.render import render
from app.routers.web.web_common import templates

PATH='/planning/super/assessment/ai-limits'
COOKIE='ai_limits_csrf'
router=APIRouter(prefix=PATH,tags=['superuser-ai-limits'])


@router.get('',name='super_ai_limits')
async def index(request:Request,q:str='',page:int=1,db=Depends(get_db),user=Depends(require_roles(UserRole.SUPERUSER))):
    page=max(1,min(page,100000));q=q.strip()[:120]
    now=await quota.clock(db);period=quota.month_start(now)
    totals=select(Usage.user_id,
        func.count().filter(Usage.state=='used').label('used'),
        func.count().filter(and_(Usage.state=='reserved',Usage.lease_until>now)).label('reserved')
    ).where(Usage.period_start==period).group_by(Usage.user_id).subquery()
    query=select(User.id,User.full_name,User.username,User.school_id,User.role,
        func.coalesce(Limit.monthly_limit,quota.DEFAULT_LIMIT).label('monthly_limit'),
        func.coalesce(totals.c.used,0).label('used'),func.coalesce(totals.c.reserved,0).label('reserved'))\
        .outerjoin(Limit,Limit.user_id==User.id).outerjoin(totals,totals.c.user_id==User.id)
    if q:
        query=query.where(or_(User.full_name.ilike('%'+q+'%'),User.username.ilike('%'+q+'%'),
            User.id==int(q) if q.isascii() and q.isdigit() and len(q)<10 else False,
            User.school_id==int(q) if q.isascii() and q.isdigit() and len(q)<10 else False))
    rows=(await db.execute(query.order_by(User.id).offset((page-1)*50).limit(51))).all()
    token=request.cookies.get(COOKIE,'')
    if len(token)!=64:token=secrets.token_hex(32)
    response=render(templates,request,'super/assessment/ai_limits.html',dict(
        user=user,rows=rows[:50],more=len(rows)>50,q=q,page=page,csrf=token,period=period.strftime('%m.%Y')))
    response.headers['Cache-Control']='no-store'
    response.set_cookie(COOKIE,token,path=PATH,httponly=True,samesite='strict',secure=request.url.scheme=='https',max_age=86400)
    return response


@router.post('',name='super_ai_limit_save')
async def save(request:Request,db=Depends(get_db),user=Depends(require_roles(UserRole.SUPERUSER))):
    form=await request.form();cookie=request.cookies.get(COOKIE,'')
    if len(cookie)!=64 or not secrets.compare_digest(cookie,str(form.get('csrf',''))):
        raise HTTPException(403,'Обновите страницу. / Бетті жаңартыңыз.')
    try:
        uid=int(str(form.get('user_id','')));limit=int(str(form.get('monthly_limit','')))
        await quota.set_limit(db,user.id,uid,limit)
        await db.commit()
    except PermissionError as exc:
        await db.rollback();raise HTTPException(403,str(exc)) from exc
    except (ValueError,TypeError) as exc:
        await db.rollback();raise HTTPException(400,str(exc)) from exc
    return RedirectResponse(request.url_for('super_ai_limits').include_query_params(q=str(uid)),303)
