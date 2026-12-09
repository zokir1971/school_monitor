"""Public audio metadata never includes the teacher-only source transcript."""
import hashlib,re
from copy import deepcopy

SOURCE_ID = re.compile(r'[0-9a-f]{32}')
AUDIO_KEY = re.compile(r'question-bank/audio/[1-9][0-9]*/[0-9a-f]{32}\.wav')
MAX_TEXT = 3000
MAX_AUDIO = 12_000_044


def normalize_source_text(value):
    if not isinstance(value,str):raise ValueError('Введите текст для озвучивания. / Дыбыстау мәтінін енгізіңіз.')
    return value.replace('\r\n','\n').replace('\r','\n').strip()


def source_text(value):
    value=normalize_source_text(value)
    if not 20<=len(value)<=MAX_TEXT or '\x00' in value:
        raise ValueError(f'Текст для аудирования: 20–{MAX_TEXT} символов; сейчас {len(value)}. / Тыңдалым мәтіні: 20–{MAX_TEXT} таңба; қазір {len(value)}.')
    return value


def text_hash(text):return hashlib.sha256(source_text(text).encode()).hexdigest()


def public_source(source):
    result=dict(id=source.id,object_key=source.object_key,language=source.language,text_hash=source.text_hash,ai_generated=True)
    return validate_public(result)


def validate_public(value):
    if not isinstance(value,dict) or set(value)!={'id','object_key','language','text_hash','ai_generated'}:
        raise ValueError('Invalid listening metadata')
    if (not isinstance(value['id'],str) or not SOURCE_ID.fullmatch(value['id'])
        or not isinstance(value['object_key'],str) or not AUDIO_KEY.fullmatch(value['object_key'])
        or value['object_key'].rsplit('/',1)[-1]!=value['id']+'.wav'
        or value['language'] not in ('kk','ru','en') or value['ai_generated'] is not True
        or not isinstance(value['text_hash'],str) or not re.fullmatch('[0-9a-f]{64}',value['text_hash'])):
        raise ValueError('Invalid listening metadata')
    return deepcopy(value)


def preserve_content(content,existing=None):
    """HTML editing may omit metadata, but may never attach/replace an audio key."""
    result=deepcopy(content);old=(existing or {}).get('_listening')
    supplied=result.get('_listening')
    if supplied is not None and supplied!=old:
        raise ValueError('Аудио нельзя заменить в редакторе задания. Создайте новое озвучивание. / Аудионы тапсырма редакторында ауыстыруға болмайды.')
    if old is not None:result['_listening']=validate_public(old)
    return result


def listening_ids(presentation):
    return {q['audio']['id']:validate_public(q['audio']) for q in presentation if q.get('audio')}


def reject_transcript_leak(question,transcript):
    def norm(s):return ' '.join(re.findall(r'\w+',s.casefold()))
    def strings(v):
        if isinstance(v,str):yield v
        elif isinstance(v,dict):
            for k,val in v.items():
                if k!='_listening':yield from strings(val)
        elif isinstance(v,(list,tuple)):
            for val in v:yield from strings(val)
    public=' '.join(strings([question.text,question.text_segments,question.instruction,question.content]))
    if norm(transcript) in norm(public):
        raise ValueError('AI повторил исходный текст в задании для ученика. / AI бастапқы мәтінді оқушы тапсырмасына көшірді.')
