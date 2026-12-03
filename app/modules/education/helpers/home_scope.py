from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from sqlalchemy import select,exists
from app.modules.education.models_home_education import HomeEducation

def today():
    try:zone=ZoneInfo('Asia/Qyzylorda')
    except ZoneInfoNotFoundError:zone=timezone(timedelta(hours=5))
    return datetime.now(zone).date()

def at_home(school_id,student_id,class_id,day=None):
    day=day or today()
    return exists(select(HomeEducation.id).where(HomeEducation.school_id==school_id,HomeEducation.student_id==student_id,HomeEducation.school_class_id==class_id,HomeEducation.is_cancelled.is_(False),HomeEducation.starts_on<=day,HomeEducation.ends_on>=day))
