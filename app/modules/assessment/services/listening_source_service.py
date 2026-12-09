"""Commit before speech IO; explicit teacher confirmation, immutable source IDs."""
import asyncio,logging
from datetime import datetime,timezone
from difflib import SequenceMatcher
from sqlalchemy import select
from app.modules.assessment.models_listening import ListeningSource as Source
from app.modules.assessment.helpers.listening_contract import SOURCE_ID,source_text,text_hash,public_source,MAX_AUDIO
from .question_language_policy import task_language
from . import ai_monthly_quota as quota


async def allowed_subject(db,user,subject_id,grade):
    from app.modules.assessment.repositories.teacher_question_bank_repo import TeacherQuestionBankRepo as Bank
    from .subject_eligibility import require_enabled
    if not getattr(user,'staff_member_id',None):raise PermissionError('Нет профиля учителя. / Мұғалім профилі жоқ.')
    if not await Bank.has_teaching_scope(db,staff_member_id=user.staff_member_id,subject_id=subject_id,grade_level=grade):
        raise PermissionError('Нет доступа к предмету и классу. / Пән мен сыныпқа қолжетімділік жоқ.')
    await require_enabled(db,[subject_id],ValueError)
    language=await task_language(db,subject_id)
    if language not in ('kk','ru','en'):raise ValueError('Выберите языковой предмет. / Тілдік пәнді таңдаңыз.')
    return language


async def own(db,identifier,user_id,lock=False):
    if not isinstance(identifier,str) or not SOURCE_ID.fullmatch(identifier):raise ValueError('Аудио не найдено. / Аудио табылмады.')
    query=select(Source).where(Source.id==identifier,Source.user_id==user_id)
    if lock:query=query.with_for_update()
    row=(await db.execute(query)).scalar_one_or_none()
    if row is None:raise ValueError('Аудио не найдено. / Аудио табылмады.')
    return row


def view(row):
    return dict(id=row.id,state=row.state,text=row.text,spoken_text=row.spoken_text or '',language=row.language,
        error=row.error_code,matching_text=SequenceMatcher(None,' '.join(row.text.casefold().split()),' '.join((row.spoken_text or '').casefold().split())).ratio()>=.97)


async def generate(*,factory,user,identifier,subject_id,grade,text,provider,storage):
    if not isinstance(identifier,str) or not SOURCE_ID.fullmatch(identifier):raise ValueError('Обновите страницу. / Бетті жаңартыңыз.')
    text=source_text(text);operation='speech:'+identifier
    # Same quota-user lock order for concurrent generation and duplicate submits.
    async with factory() as db:
        language=await allowed_subject(db,user,subject_id,grade)
        await quota.lock_user(db,user.id)
        existing=await db.get(Source,identifier)
        if existing:
            if existing.user_id!=user.id or existing.subject_id!=subject_id or existing.text_hash!=text_hash(text):raise ValueError('Параметры озвучивания изменены. / Дыбыстау параметрлері өзгерді.')
            return view(existing)
        await quota.reserve(db,user.id,operation)
        row=Source(id=identifier,user_id=user.id,subject_id=subject_id,language=language,text=text,text_hash=text_hash(text),state='running',
            model=provider.settings.OPENAI_SPEECH_MODEL,voice=provider.settings.OPENAI_SPEECH_VOICE)
        db.add(row);await db.commit()
    key=f'question-bank/audio/{user.id}/{identifier}.wav'
    try:
        result=await provider.synthesize(text=text,language=language)
        if not result.audio or len(result.audio)>MAX_AUDIO or not result.audio.startswith(b'RIFF') or result.audio[8:12]!=b'WAVE':raise ValueError('speech_response')
        await storage.save(content=result.audio,object_key=key,content_type='audio/wav')
        async with factory() as db:
            await quota.consume(db,user.id,operation)
            row=await own(db,identifier,user.id,True)
            row.object_key=key;row.spoken_text=result.transcript;row.state='ready'
            await db.commit();return view(row)
    except BaseException as exc:
        logging.getLogger(__name__).warning('Speech request failed: source=%s owner=%s error_class=%s',identifier,user.id,type(exc).__name__)
        # A lost HTTP response after commit must not destroy a successful audio.
        async with factory() as db:
            await quota.lock_user(db,user.id)
            row=await own(db,identifier,user.id,True)
            if row.state in ('ready','confirmed'):return view(row)
            row.state='failed';row.error_code=str(exc) if str(exc).startswith('speech_') and len(str(exc))<40 else 'speech_failed'
            await quota.release(db,user.id,operation);await db.commit()
            output=view(row)
        if isinstance(exc,asyncio.CancelledError):raise
        return output


async def confirm(db,*,user,identifier,subject_id,grade,text,storage):
    language=await allowed_subject(db,user,subject_id,grade)
    row=await own(db,identifier,user.id,True)
    if row.state not in ('ready','confirmed') or row.subject_id!=subject_id or row.language!=language or row.text_hash!=text_hash(text):
        raise ValueError('Сначала озвучьте текущий текст и прослушайте аудио. / Алдымен ағымдағы мәтінді дыбыстап, аудионы тыңдаңыз.')
    if not row.object_key or not await storage.exists(object_key=row.object_key):raise ValueError('Аудиофайл отсутствует. / Аудиофайл жоқ.')
    row.state='confirmed';row.confirmed_at=row.confirmed_at or datetime.now(timezone.utc)
    await db.flush();return view(row)


async def for_request(db,*,identifier,text,subject_id,language,staff_member_id):
    from app.modules.users.models import User
    from app.modules.assessment.helpers.listening_contract import source_text
    if not isinstance(identifier,str) or not SOURCE_ID.fullmatch(identifier):raise ValueError('Аудио не найдено. / Аудио табылмады.')
    # Authorization uses the actual source owner's staff link, not a posted user ID.
    row=await db.get(Source,identifier)
    if row is None:raise ValueError('Аудио не найдено. / Аудио табылмады.')
    owner=await db.get(User,row.user_id)
    if owner is None or owner.staff_member_id!=staff_member_id or not owner.is_active:raise PermissionError('Чужое аудио недоступно. / Басқа автордың аудиосы қолжетімсіз.')
    if row.state!='confirmed' or row.subject_id!=subject_id or row.language!=getattr(language,'value',language) or row.text_hash!=text_hash(text):
        raise ValueError('Подтвердите аудио для текущего текста, предмета и языка. / Ағымдағы мәтін, пән және тіл үшін аудионы растаңыз.')
    from app.core.storage.factory import get_storage
    if not row.object_key or not await get_storage().exists(object_key=row.object_key):raise ValueError('Аудиофайл отсутствует. / Аудиофайл жоқ.')
    return public_source(row),source_text(row.text)
