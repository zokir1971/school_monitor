"""Teacher audio authoring; private text is never served by pupil routes."""
import hmac,secrets
from fastapi import APIRouter,Depends,Request,HTTPException
from fastapi.responses import JSONResponse
from app.db.session import get_db,async_session_maker
from app.modules.users.deps import require_teacher_workspace
from app.modules.assessment.helpers.bank_access import require_bank_reader
from app.modules.assessment.services import listening_source_service as service
from app.modules.assessment.helpers.listening_contract import MAX_AUDIO,SOURCE_ID
from app.modules.assessment.helpers.audio_response import wav_response
from app.core.storage.factory import get_storage
from app.modules.assessment.ai.listening_speech_provider import ListeningSpeechProvider

router=APIRouter()
COOKIE='listening_author_csrf'

def check_csrf(request):
    expected=request.cookies.get(COOKIE,'');actual=request.headers.get('X-Listening-CSRF','')
    if not expected or not hmac.compare_digest(expected,actual):raise HTTPException(403,'Обновите страницу. / Бетті жаңартыңыз.')

async def body(request):
    raw=bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>30000:raise HTTPException(413,'Текст слишком большой. / Мәтін тым үлкен.')
    import json
    try:
        value=json.loads(raw)
        if not isinstance(value,dict):raise ValueError()
        if type(value.get('subject_id')) is not int or type(value.get('grade')) is not int or not 1<=value['grade']<=11:raise ValueError()
        return value
    except (ValueError,UnicodeError):raise HTTPException(400,'Проверьте параметры. / Параметрлерді тексеріңіз.') from None


def output(request,row):
    row=dict(row)
    if row['state'] in ('ready','confirmed'):
        row['audio_url']=str(request.url_for('teacher_question_bank_listening_audio',source_id=row['id']))
    return JSONResponse(row,headers={'Cache-Control':'no-store'})


@router.post('/ai/listening/generate',name='teacher_listening_generate')
async def generate(request:Request,db=Depends(get_db),user=Depends(require_teacher_workspace)):
    check_csrf(request);value=await body(request)
    from types import SimpleNamespace
    actor=SimpleNamespace(id=user.id,staff_member_id=user.staff_member_id)
    await db.commit()  # Release the authentication read connection before speech IO.
    try:
        result=await service.generate(factory=async_session_maker,user=actor,identifier=value.get('id'),
            subject_id=value['subject_id'],grade=value['grade'],text=value.get('text'),provider=ListeningSpeechProvider(),storage=get_storage())
        from app.modules.assessment.services import ai_monthly_quota
        async with async_session_maker() as budget_db:
            result['budget']=await ai_monthly_quota.status(budget_db,actor.id)
        return output(request,result)
    except PermissionError as exc:raise HTTPException(403,str(exc)) from exc
    except ValueError as exc:raise HTTPException(400,str(exc)) from exc


@router.get('/ai/listening/{source_id}',name='teacher_listening_status')
async def status(request:Request,source_id:str,db=Depends(get_db),user=Depends(require_teacher_workspace)):
    try:
        result=service.view(await service.own(db,source_id,user.id))
        from app.modules.assessment.services import ai_monthly_quota
        result['budget']=await ai_monthly_quota.status(db,user.id)
        return output(request,result)
    except ValueError as exc:raise HTTPException(404,str(exc)) from exc


@router.post('/ai/listening/{source_id}/confirm',name='teacher_listening_confirm')
async def confirm(request:Request,source_id:str,db=Depends(get_db),user=Depends(require_teacher_workspace)):
    check_csrf(request);value=await body(request)
    if value.get('reviewed') is not True:raise HTTPException(400,'Подтвердите проверку аудио. / Аудионы тексергеніңізді растаңыз.')
    try:
        result=await service.confirm(db,user=user,identifier=source_id,subject_id=value['subject_id'],grade=value['grade'],text=value.get('text'),storage=get_storage())
        await db.commit();return output(request,result)
    except PermissionError as exc:await db.rollback();raise HTTPException(403,str(exc)) from exc
    except ValueError as exc:await db.rollback();raise HTTPException(400,str(exc)) from exc


@router.get('/teacher/question-bank/listening/{source_id}/audio',name='teacher_question_bank_listening_audio')
async def audio(request:Request,source_id:str,db=Depends(get_db),user=Depends(require_bank_reader)):
    from sqlalchemy import select,or_
    from app.modules.assessment.models_listening import ListeningSource as Source
    from app.modules.assessment.models import QuestionBankItem as Item
    from app.modules.assessment.models_work_plans import AssessmentWorkPlan as Plan,AssessmentWorkPlanItem as Saved
    if not SOURCE_ID.fullmatch(source_id):raise HTTPException(404)
    row=await db.get(Source,source_id)
    if row is None or row.state not in ('ready','confirmed'):raise HTTPException(404)
    if row.user_id!=user.id:
        linked=await db.scalar(select(Item.id).where(Item.status.in_(('ready','review')),
            Item.content.contains({'_listening':{'id':source_id}})).limit(1))
        saved=await db.scalar(select(Saved.id).join(Plan,Plan.id==Saved.work_plan_id).where(Plan.created_by_user_id==user.id,
            or_(*(Saved.payloads.contains({lang:{'content':{'_listening':{'id':source_id}}}}) for lang in ('kk','ru','en')))).limit(1))
        if linked is None and saved is None:raise HTTPException(404)
    key=row.object_key
    await db.commit()
    try:content=await get_storage().read(object_key=key,max_bytes=MAX_AUDIO)
    except (ValueError,OSError,FileNotFoundError):raise HTTPException(404) from None
    return wav_response(content,request.headers.get('range'))
