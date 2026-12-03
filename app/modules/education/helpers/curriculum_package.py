"""Expand one multi-appendix, multi-grade package; never infer missing normative hours."""
import json,re,hashlib,unicodedata
from decimal import Decimal
from app.modules.education.services.study_plan_service import StudyPlanService as Plans,integer,text
from app.modules.education.helpers.study_plan_policy import StudyPlanError as Error,amount
FORMAT='school-monitor.curriculum-package.v1'
MAX_BYTES=5_000_000
HEADER_KEYS=('title_ru','title_kk','legal_reference','source_url','appendix','school_kind','language','grade','track','year_from','year_to','variable_weekly','variable_annual','total_weekly','total_annual','notes_ru','notes_kk','delivery','home_profile','home_flex')
LINE_KEYS=('subject_id','name_ru','name_kk','component','weekly','annual','split_policy')

def canonical(value):
    if isinstance(value,Decimal):return format(value,'.2f')
    if isinstance(value,dict):return {str(k):canonical(v)for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [canonical(v)for v in value]
    return value

def digest(value):return hashlib.sha256(json.dumps(canonical(value),ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def normalized(value):return ' '.join(re.sub(r'[^\w]+',' ',unicodedata.normalize('NFKC',str(value)).casefold().replace('ё','е')).split())

def decode(data):
    if not data or len(data)>MAX_BYTES:raise Error('package_size')
    def pairs(items):
        obj={}
        for key,value in items:
            if key in obj:raise Error('package_format')
            obj[key]=value
        return obj
    try:payload=json.loads(data.decode('utf-8-sig'),object_pairs_hook=pairs,parse_float=str,
        parse_constant=lambda value:(_ for _ in()).throw(Error('package_format')))
    except (UnicodeError,ValueError,RecursionError):raise Error('package_format')from None
    try:expand(payload)
    except Error:raise
    except (TypeError,KeyError,AttributeError,ValueError,RecursionError):raise Error('package_format')from None
    try:return canonical(payload)
    except RecursionError:raise Error('package_format')from None

def expand(payload):
    if not isinstance(payload,dict)or payload.get('format')!=FORMAT:raise Error('package_format')
    family=text(payload,'code',35)
    if not re.fullmatch('[a-zA-Z0-9_-]+',family):raise Error('package_format')
    appendices=payload.get('appendices')
    if not isinstance(appendices,list)or not 1<=len(appendices)<=200:raise Error('package_format')
    variants=[];sources={};codes=set();app_keys=set();line_count=0
    for app in appendices:
        key=text(app,'key',20)
        if not re.fullmatch('[a-zA-Z0-9_-]+',key)or key in app_keys:raise Error('package_format')
        app_keys.add(key)
        language=text(app,'language',5)
        grades=app.get('grades');subjects=app.get('subjects')
        if not isinstance(grades,dict)or not 1<=len(grades)<=12 or not isinstance(subjects,list)or not 1<=len(subjects)<=100:raise Error('package_format')
        rows=[];used_keys=set()
        for subject in subjects:
            source=text(subject,'source_name',255)
            source_code=text(subject,'subject_code',100,False)
            skey=digest({'name':normalized(source),'code':source_code})[:24]
            component=str(subject.get('component','invariant'))
            if (skey,component)in used_keys:raise Error('duplicate')
            used_keys.add((skey,component))
            if skey not in sources:sources[skey]={'key':skey,'source_name':source,'subject_code':source_code}
            if len(sources)>900:raise Error('package_size')
            component=str(subject.get('component','invariant'))
            if component not in {'invariant','variable'}:raise Error('package_format')
            hours=subject.get('hours')
            if not isinstance(hours,dict)or not hours or set(hours)-set(grades):raise Error('package_format')
            rows.append((subject,skey,component,hours))
        for grade_key,settings in grades.items():
            grade=integer(grade_key,1,12)
            if str(grade)!=grade_key:raise Error('package_format')
            context=dict(payload);context.update(app);context.update(settings);context['grade']=grade
            context.setdefault('track','');context.setdefault('notes_ru','');context.setdefault('notes_kk','')
            for field in ['variable_weekly','variable_annual','total_weekly','total_annual']:
                if field not in settings:raise Error('package_format')
            header=Plans.header(context)
            code=str(settings.get('family_code')or f'{family}-{key}-{language}-g{grade}-{header["track"]or"general"}')
            if len(code)>80 or not re.fullmatch('[a-zA-Z0-9_-]+',code)or code in codes:raise Error('package_format')
            codes.add(code);lines=[]
            for subject,skey,component,hours in rows:
                if grade_key not in hours:continue
                pair=hours[grade_key]
                if not isinstance(pair,dict)or set(pair)!={'weekly','annual'}:raise Error('package_format')
                w=amount(pair['weekly'],80);a=amount(pair['annual'])
                if not w or not a:raise Error('hours')
                lines.append(dict(source_key=skey,component=component,weekly=w,annual=a,
                    name_ru=text(subject,'name_ru',255,False),name_kk=text(subject,'name_kk',255,False),
                    split_policy=text(subject,'split_policy',500,False)))
            fixed=[r for r in lines if r['component']=='invariant'];variable=[r for r in lines if r['component']=='variable']
            if not fixed:raise Error('empty')
            if sum((r['weekly']for r in fixed),Decimal(0))+header['variable_weekly']!=header['total_weekly']or sum((r['annual']for r in fixed),Decimal(0))+header['variable_annual']!=header['total_annual']:raise Error('totals')
            if sum((r['weekly']for r in variable),Decimal(0))<header['variable_weekly']or sum((r['annual']for r in variable),Decimal(0))<header['variable_annual']:raise Error('budget')
            if variable and not header['variable_weekly']:raise Error('budget')
            line_count+=len(lines)
            if len(variants)>=1500 or line_count>30000:raise Error('package_size')
            variants.append(dict(code=code,appendix_key=key,header=header,lines=lines))
    if len(variants)>1500:raise Error('package_size')
    return variants,list(sources.values())
