"""Superuser selects a school, with their own identity and an explicit exit."""
from zoneinfo import ZoneInfo
from urllib.parse import urlencode
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import raiseload
from starlette.responses import RedirectResponse
from app.db.session import get_db
from app.modules.users.deps import require_roles
from app.modules.users.enums import UserRole
from app.modules.org.models import School, Region, District
from app.modules.users.school_support import SESSION_KEY, new_selection
from app.modules.users.models_school_support import school_support_audit
from app.core.access_session import csrf_token, csrf_matches
from app.modules.planning.utils.academic_year import current_academic_year
from app.routers.web.helpers.render import render
from app.routers.web.web_common import templates

router = APIRouter(prefix="/super/school-access", tags=["Superuser.SchoolAccess"])


def require_super(user):
    if user.role != UserRole.SUPERUSER or not user.is_active:raise HTTPException(403)


def filter_id(value):
    value = str(value or '').strip()
    if not value:return None
    if len(value)>10 or not value.isascii() or not value.isdigit() or not 1 <= int(value) <= 2147483647:
        raise HTTPException(400, "Некорректный фильтр. Обновите страницу. / Сүзгі қате. Бетті жаңартыңыз.")
    return int(value)


def page_url(*, q, drafts, region_id, district_id, school_id, page):
    params = dict(page=page)
    if q:params['q'] = q
    if drafts:params['drafts'] = 'true'
    for key, value in dict(region_id=region_id,district_id=district_id,school_id=school_id).items():
        if value is not None:params[key] = value
    return '/super/school-access?' + urlencode(params)


async def filter_options(db, region_id, district_id, school_id):
    regions = list((await db.execute(select(Region.id, Region.name).order_by(Region.name, Region.id))).mappings())
    if region_id is not None and region_id not in {r['id'] for r in regions}:
        raise HTTPException(400, "Регион не найден. Обновите фильтры. / Өңір табылмады. Сүзгілерді жаңартыңыз.")
    query = select(District.id, District.name, District.region_id)
    if region_id is not None:query = query.where(District.region_id == region_id)
    districts = list((await db.execute(query.order_by(District.name, District.id))).mappings())
    reset = False
    if district_id is not None and district_id not in {r['id'] for r in districts}:
        district_id, school_id, reset = None, None, True
    schools = []
    if district_id is not None:
        schools = list((await db.execute(select(School.id, School.name).where(
            School.district_id == district_id).order_by(School.name, School.id))).mappings())
    if school_id is not None and school_id not in {r['id'] for r in schools}:
        school_id, reset = None, True
    return dict(regions=regions,districts=districts,filter_schools=schools,
                region_id=region_id,district_id=district_id,school_id=school_id,filters_reset=reset)


@router.get("", name="super_school_access")
async def index(request: Request, q: str = "", drafts: bool = False, page: int = 1,
                region_id: str = "", district_id: str = "", school_id: str = "",
                db: AsyncSession = Depends(get_db), user=Depends(require_roles(UserRole.SUPERUSER))):
    require_super(user)
    q = q.strip()[:120];page = min(max(page, 1), 10000);year = current_academic_year()
    options = await filter_options(db, filter_id(region_id), filter_id(district_id), filter_id(school_id))
    region_id, district_id, school_id = (options[k] for k in ('region_id','district_id','school_id'))
    if options['filters_reset']:page = 1
    rows = list((await db.execute(text("""
        SELECT s.id, s.name, d.name AS district, r.name AS region, p.id AS plan_id,
               p.academic_year, p.status AS plan_status
        FROM schools s LEFT JOIN districts d ON d.id=s.district_id
        LEFT JOIN regions r ON r.id=d.region_id
        LEFT JOIN school_plans p ON p.school_id=s.id AND p.academic_year=:year
        WHERE (:q='' OR s.name ILIKE :like_q OR s.id::text=:q OR d.name ILIKE :like_q OR r.name ILIKE :like_q)
          AND (CAST(:region_id AS integer) IS NULL OR d.region_id=CAST(:region_id AS integer))
          AND (CAST(:district_id AS integer) IS NULL OR s.district_id=CAST(:district_id AS integer))
          AND (CAST(:school_id AS integer) IS NULL OR s.id=CAST(:school_id AS integer))
          AND (:drafts IS FALSE OR p.status='draft')
        ORDER BY s.name,s.id LIMIT 51 OFFSET :offset
    """), dict(year=year,q=q,like_q='%'+q.replace(chr(92),chr(92)*2).replace('%',chr(92)+'%').replace('_',chr(92)+'_')+'%',drafts=drafts,offset=(page-1)*50,region_id=region_id,district_id=district_id,school_id=school_id))).mappings())
    history = list((await db.execute(text("""SELECT a.id,a.school_id,s.name AS school_name,
        a.actor_user_id,u.full_name AS actor_name,a.action,a.method,a.path,a.created_at
        FROM school_support_audit a JOIN schools s ON s.id=a.school_id
        JOIN users u ON u.id=a.actor_user_id ORDER BY a.id DESC LIMIT 30"""))).mappings())
    response = render(templates,request,"super_school_access/index.html",dict(user=user,schools=rows[:50],
        q=q,drafts=drafts,page=page,has_next=len(rows)>50,current_year=year,csrf=csrf_token(request),**options,
        previous_url=page_url(q=q,drafts=drafts,region_id=region_id,district_id=district_id,school_id=school_id,page=max(1,page-1)),
        next_url=page_url(q=q,drafts=drafts,region_id=region_id,district_id=district_id,school_id=school_id,page=page+1),history=[dict(r,created_at=r['created_at'].astimezone(ZoneInfo('Asia/Qyzylorda')).strftime('%d.%m.%Y %H:%M')) for r in history]))
    response.headers['Cache-Control']='no-store'
    return response


@router.post("/enter", name="super_school_access_enter")
async def enter(request: Request, db: AsyncSession=Depends(get_db), user=Depends(require_roles(UserRole.SUPERUSER))):
    require_super(user)
    form = await request.form()
    if len(form.getlist('csrf')) != 1 or not csrf_matches(request,form.get('csrf')):raise HTTPException(403)
    try:sid=int(form.get('school_id','0'))
    except (ValueError,TypeError):raise HTTPException(400)
    school=await db.scalar(select(School).options(raiseload('*')).where(School.id==sid))
    if school is None:raise HTTPException(404)
    selection=new_selection(user,school.id)
    await db.execute(school_support_audit.insert().values(actor_user_id=user.id,school_id=school.id,
        context_id=selection['context_id'],action='enter',method='POST',path='/super/school-access/enter'))
    await db.commit()
    request.session[SESSION_KEY]=selection
    response=RedirectResponse('/planning/school/' if form.get('target')=='planning' else '/dashboards/l3',303)
    response.headers['Cache-Control']='no-store'
    return response


@router.post("/exit", name="super_school_access_exit")
async def exit_school(request: Request, db: AsyncSession=Depends(get_db), user=Depends(require_roles(UserRole.SUPERUSER))):
    require_super(user)
    form=await request.form()
    if len(form.getlist('csrf')) != 1 or not csrf_matches(request,form.get('csrf')):raise HTTPException(403)
    value=request.session.get(SESSION_KEY)
    if value and value.get('actor_id')==user.id:
        await db.execute(school_support_audit.insert().values(actor_user_id=user.id,school_id=value['school_id'],
            context_id=value['context_id'],action='exit',method='POST',path='/super/school-access/exit'))
        await db.commit()
    request.session.pop(SESSION_KEY,None)
    return RedirectResponse('/dashboards',303,headers={'Cache-Control':'no-store'})
