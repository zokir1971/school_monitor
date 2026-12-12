"""Read-only history of a teacher's AI attempts, including partial recoveries."""
import re
from datetime import timezone, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from app.modules.assessment.repositories.teacher_ai_question_run_repo import TeacherAIQuestionRunRepo as Repo

PAGE_SIZE = 20


def integer(value, maximum):
    value = str(value or '')
    return int(value) if re.fullmatch(r'[1-9][0-9]{0,9}',value) and int(value)<=maximum else None


def history_row(row):
    result = dict(row)
    total = integer(result.get('total_count'),10) or 0
    saved = min(integer(result.get('saved_count'),10) or 0,total)
    recovery = bool(result.get('can_recover')) and total>0
    first = result.get('first_unsaved')
    if type(first) is not int or not 0<=first<total: first=0
    result.update(total_count=total,saved_count=saved,remaining_count=total-saved,
        grade_level=integer(result.get('grade_level'),12),quarter=integer(result.get('quarter'),4),
        can_recover=recovery,continue_index=first)
    result['state'] = ('unfinished' if saved<total else 'saved') if recovery else (
        'saved' if result.get('status')=='completed' else 'running' if result.get('status')=='running' else 'failed')
    value = result.get('created_at')
    if value:
        try: zone=ZoneInfo('Asia/Qyzylorda')
        except ZoneInfoNotFoundError: zone=timezone(timedelta(hours=5))
        if value.tzinfo is None:value=value.replace(tzinfo=timezone.utc)
        result['created_label']=value.astimezone(zone).strftime('%d.%m.%Y %H:%M')
    else:result['created_label']=''
    return result


class TeacherAIHistoryService:
    @staticmethod
    async def list(db, *, user_id, view='unfinished', page=1):
        if view not in ('unfinished','all') or type(page) is not int or not 1<=page<=10000:
            raise ValueError('Некорректная страница истории / Тарих беті дұрыс емес.')
        rows=await Repo.history(db,user_id=user_id,only_unfinished=view=='unfinished',
                                limit=PAGE_SIZE+1,offset=(page-1)*PAGE_SIZE)
        return dict(rows=[history_row(row) for row in rows[:PAGE_SIZE]],view=view,page=page,
                    has_next=len(rows)>PAGE_SIZE,has_previous=page>1)
