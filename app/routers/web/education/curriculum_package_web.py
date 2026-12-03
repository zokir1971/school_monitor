from fastapi import APIRouter,Depends,Request,HTTPException
from starlette.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from app.db.session import get_db
from app.modules.users.deps import require_roles
from app.modules.users.enums import UserRole
from app.core.i18n import resolve_language
from app.routers.web.education.class_curriculum_web import show
from app.routers.web.education.study_plan_web import submitted,location
from app.modules.education.helpers.study_plan_i18n import translator
from app.modules.education.helpers.study_plan_policy import StudyPlanError
from app.modules.education.services import curriculum_package_service as Service
from app.modules.education.services.study_plan_service import integer
from app.modules.education.helpers.curriculum_package import MAX_BYTES
from app.modules.education.models_curriculum_import import CurriculumImport
router=APIRouter(tags=['education-curriculum-import'])

async def page(request,user,db,iid=None,message=None,status_code=200):
    report=None
    if iid:
        item=await Service.owned(db,user.id,iid)
        report=await Service.review(db,item)
    recent=list((await db.scalars(select(CurriculumImport).where(CurriculumImport.owner_id==user.id).order_by(CurriculumImport.id.desc()).limit(20))).all())
    response=show(request,user,'education/curriculum_package.html',dict(tr=translator(resolve_language(request,user)),lang=resolve_language(request,user),report=report,recent=recent,message_key=message))
    response.status_code=status_code;return response

@router.get('/planning/super/education/study-plans/import',name='super_curriculum_package')
async def index(request:Request,import_id:int|None=None,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SUPERUSER))):
    try:return await page(request,user,db,import_id,message='package_preview_deleted'if request.query_params.get('notice')=='package_preview_deleted'else None)
    except StudyPlanError:raise HTTPException(404)from None

@router.post('/planning/super/education/study-plans/import',name='super_curriculum_package_upload')
async def upload(request:Request,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SUPERUSER))):
    # Limit the whole request before multipart parsing; do not trust Content-Length.
    body=bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body)>MAX_BYTES+65536:raise HTTPException(413,translator(resolve_language(request,user))('package_size'))
    request._body=bytes(body)
    form=await submitted(request,user)
    file=form.get('package')
    try:
        if not hasattr(file,'read')or not str(file.filename).lower().endswith('.json'):raise StudyPlanError('package_format')
        data=await file.read(MAX_BYTES+1)
        iid=await Service.stage(db,user.id,str(file.filename),data);await db.commit()
        return RedirectResponse(location(request,'super_curriculum_package',import_id=iid),303)
    except StudyPlanError as exc:
        await db.rollback();return await page(request,user,db,message=str(exc),status_code=400)
    finally:
        if hasattr(file,'close'):await file.close()

@router.post('/planning/super/education/study-plans/import/{import_id}',name='super_curriculum_package_action')
async def action(request:Request,import_id:int,db:AsyncSession=Depends(get_db),user=Depends(require_roles(UserRole.SUPERUSER))):
    form=await submitted(request,user)
    try:
        item=await Service.owned(db,user.id,import_id)
        if form.get('action')=='delete_preview':
            await Service.delete_preview(db,user.id,import_id)
            await db.commit()
            return RedirectResponse(location(request,'super_curriculum_package',notice='package_preview_deleted'),303)
        elif form.get('action')=='check':
            mapping={k.removeprefix('subject_'):v for k,v in form.items()if k.startswith('subject_')and v}
            await Service.check(db,user.id,import_id,mapping)
        elif form.get('action')=='apply':await Service.apply(db,user.id,import_id,str(form.get('revision','')))
        elif form.get('action')=='publish':await Service.publish_batch(db,user.id,import_id,form.get('confirmed')=='yes')
        else:raise StudyPlanError('fields')
        await db.commit();return RedirectResponse(location(request,'super_curriculum_package',import_id=import_id),303)
    except StudyPlanError as exc:
        await db.rollback()
        if str(exc)=='missing':raise HTTPException(404)from None
        return await page(request,user,db,import_id,message=str(exc),status_code=400)
    except IntegrityError:
        await db.rollback();return await page(request,user,db,import_id,message='conflict',status_code=409)
