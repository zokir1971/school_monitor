"""Task language follows the subject, independently of UI/instruction language."""
import re
from sqlalchemy import select
from app.modules.education.models import Subject

KAZAKH_ROLES = frozenset(('kz_language', 'kz_literature', 'kz_combined'))
RUSSIAN_ROLES = frozenset(('ru_language', 'ru_literature', 'ru_combined'))
KAZAKH_NAMES = frozenset(('қазақ тілі', 'қазақ әдебиеті', 'қазақ тілі мен әдебиеті',
    'казахский язык', 'казахская литература', 'казахский язык и литература'))
RUSSIAN_NAMES = frozenset(('орыс тілі', 'орыс әдебиеті', 'орыс тілі мен әдебиеті',
    'русский язык', 'русская литература', 'русский язык и литература'))
ENGLISH_NAMES = frozenset(('ағылшын тілі', 'английский язык', 'english', 'english language'))
ENGLISH_CODES = frozenset(('english', 'english_language', 'english-language', 'angliyskiy-yazyk'))


def subject_language(subject):
    role = getattr(subject, 'curriculum_role', None)
    if role in KAZAKH_ROLES:
        return 'kk'
    if role in RUSSIAN_ROLES:
        return 'ru'
    names = set()
    for attr in ('name_kz', 'name_ru'):
        name = re.sub(r'\s*\([^)]*\)\s*', ' ', getattr(subject, attr, '') or '')
        names.add(' '.join(name.casefold().split()))
    if names & KAZAKH_NAMES:
        return 'kk'
    if names & RUSSIAN_NAMES:
        return 'ru'
    # The historical role "english" also covers German/French and generic
    # foreign-language lines. Only an explicit English name/code is sufficient.
    if names & ENGLISH_NAMES or (getattr(subject, 'code', '') or '').casefold() in ENGLISH_CODES:
        return 'en'
    return None


async def task_language(db, subject_id):
    subject = (await db.execute(select(Subject).where(Subject.id == subject_id))).scalar_one_or_none()
    return subject_language(subject) if subject is not None else None


def require_subject_language(language, expected):
    if expected is None or getattr(language, 'value', language) == expected:
        return
    messages = {
        'kk': 'Қазақ тілі мен әдебиеті тапсырмалары қазақ тілінде құрылады. / Для казахского языка и литературы выберите казахский язык задания.',
        'ru': 'Орыс тілі мен әдебиеті тапсырмалары орыс тілінде құрылады. / Для русского языка и литературы выберите русский язык задания.',
        'en': 'Ағылшын тілі тапсырмалары ағылшын тілінде құрылады. / Для английского языка выберите английский язык задания.',
    }
    raise ValueError(messages[expected])


async def monolingual_item(db, item):
    return getattr(item.language, 'value', item.language) == await task_language(db, item.subject_id)


# Compatibility for integrations that still ask about Kazakh subjects explicitly.
def kazakh_subject(subject):
    return subject_language(subject) == 'kk'


async def kazakh_only(db, subject_id):
    return await task_language(db, subject_id) == 'kk'


def require_kazakh(language):
    require_subject_language(language, 'kk')
