"""Process configuration only: no account, role, or stored report changes."""
from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings,SettingsConfigDict
from pydantic import field_validator

class FeatureSettings(BaseSettings):
    ASSESSMENT_ENABLED: bool = True
    SCHOOL_EDUCATION_ENABLED: bool = True
    RESTRICTED_MODULES_SUPERUSER_ONLY: bool = True
    PILOT_SCHOOL_IDS: str = ''
    REGION_ADMIN_MODULES_ENABLED: bool = False

    @field_validator('PILOT_SCHOOL_IDS')
    @classmethod
    def validate_pilot_ids(cls,value):
        ids=[]
        if not value.strip():return ''
        for part in value.split(','):
            part=part.strip()
            if not part.isascii() or not part.isdigit() or not 1<=int(part)<=2147483647:
                raise ValueError('PILOT_SCHOOL_IDS must contain positive school IDs separated by commas')
            ids.append(int(part))
        return ','.join(str(i)for i in sorted(set(ids)))
    model_config = SettingsConfigDict(env_file=str(Path(__file__).resolve().parents[2]/'.env.features'),
                                     env_file_encoding='utf-8-sig',extra='ignore',case_sensitive=False)

@lru_cache(maxsize=1)
def get_features():return FeatureSettings()

def pilot_school_ids():
    value=getattr(get_features(),'PILOT_SCHOOL_IDS','')
    return frozenset(int(i)for i in value.split(',')if i.strip())

def _field(user,key,default=None):
    return user.get(key,default) if isinstance(user,dict) else getattr(user,key,default)

def restricted_modules_allowed(user=None):
    if not get_features().RESTRICTED_MODULES_SUPERUSER_ONLY:return True
    role=_field(user,'role');role=getattr(role,'value',role)
    if role=='superuser':return True
    if _field(user,'is_active',True) is False:return False
    if role=='region_admin' and getattr(get_features(),'REGION_ADMIN_MODULES_ENABLED',False):return True
    return role in {'school_admin','school_staff','teacher'} and _field(user,'school_id') in pilot_school_ids()

def portal_school_allowed(school_id):
    return assessment_enabled() and (not get_features().RESTRICTED_MODULES_SUPERUSER_ONLY or school_id in pilot_school_ids())

def portal_entry_enabled():
    return assessment_enabled() and (not get_features().RESTRICTED_MODULES_SUPERUSER_ONLY or bool(pilot_school_ids()))

def assessment_enabled():return get_features().ASSESSMENT_ENABLED

def school_education_enabled(user=None):
    role=user.get('role') if isinstance(user,dict) else getattr(user,'role',None)
    return get_features().SCHOOL_EDUCATION_ENABLED or getattr(role,'value',role)=='superuser'

def report_enabled(code):
    return assessment_enabled() or getattr(code,'value',code)!='knowledge_quality_table'

def snapshot_has_assessment(snapshot):
    if not isinstance(snapshot,dict):return False
    if snapshot.get('report_code')=='knowledge_quality_table' or snapshot.get('kind')=='vsk_assessment_quality':return True
    if snapshot.get('kind')=='vsk_assessment_summary' or snapshot.get('report_code') in ('class_summary','teacher_analysis'):
        return ('quality' in (snapshot.get('inspection') or {}).get('sections',[])
                or bool(snapshot.get('rows') or snapshot.get('objectives') or snapshot.get('dynamics')))
    if snapshot.get('report_code')=='analytical_reference':
        return any(e.get('code')=='knowledge_quality_table' or (e.get('code') in ('class_summary','teacher_analysis') and bool(e.get('totals')))
                   for e in snapshot.get('entries',[]) if isinstance(e,dict))
    return False
