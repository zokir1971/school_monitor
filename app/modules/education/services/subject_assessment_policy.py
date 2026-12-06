"""Superuser bulk flags. Caller owns commit; scope/version checked before any update."""
import hashlib
import json
from sqlalchemy import select, update, func, or_
from app.modules.education.models import Subject, SubjectCategory
from app.modules.education.services.subject_options import subject_order

class PolicyConflict(ValueError):
    pass


def filters(q='', category_id='', assessment_state='all'):
    q = str(q).strip()
    if len(q) > 200 or assessment_state not in ('all','enabled','disabled'):
        raise ValueError('Некорректные фильтры. / Сүзгілер қате.')
    category = None
    if str(category_id):
        try:
            category = int(category_id)
        except (ValueError,TypeError):
            raise ValueError('Некорректная категория. / Санат қате.') from None
        if not 0 <= category <= 2147483647:
            raise ValueError('Некорректная категория. / Санат қате.')
    return dict(q=q,category_id=category,assessment_state=assessment_state)


def clauses(values):
    result=[]
    if values['q']:
        value=values['q'].replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        result.append(or_(*(c.ilike('%'+value+'%',escape='\\') for c in (Subject.code,Subject.name_kz,Subject.name_ru))))
    if values['category_id'] is not None:
        result.append(Subject.category_id==values['category_id'] if values['category_id'] else Subject.category_id.is_(None))
    if values['assessment_state']!='all':
        result.append(Subject.assessment_enabled.is_(values['assessment_state']=='enabled'))
    return result


def fingerprint(rows, values):
    data=[values,[(r.id,r.code,r.name_kz,r.name_ru,r.category_id,r.is_active,r.assessment_enabled,str(r.updated_at)) for r in rows]]
    return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


async def page(db, values, *, lock=False):
    query=select(Subject).where(*clauses(values))
    if lock:
        query=query.order_by(Subject.id).with_for_update().execution_options(populate_existing=True)
    else:
        query=query.order_by(*subject_order())
    rows=list((await db.scalars(query.limit(2001))).all())
    if len(rows)>2000:
        raise ValueError('Найдено более 2000 предметов. Уточните фильтр. / 2000-нан астам пән табылды. Сүзгіні нақтылаңыз.')
    # The snapshot uses ID order regardless of the display ordering.
    version=fingerprint(sorted(rows,key=lambda r:r.id),values)
    categories=list((await db.scalars(select(SubjectCategory).order_by(SubjectCategory.sort_order,SubjectCategory.id))).all())
    return dict(rows=rows,filters=values,snapshot=version,categories=categories,
                category_by_id={c.id:c for c in categories},total=len(rows),enabled=sum(r.assessment_enabled for r in rows))


async def save(db, values, row_ids, enabled_ids, expected):
    current=await page(db,values,lock=True)
    try:
        ids=[int(v) for v in row_ids];enabled=[int(v) for v in enabled_ids]
    except (ValueError,TypeError):
        raise PolicyConflict('Список предметов изменён. Обновите страницу. / Пәндер тізімі өзгерді. Бетті жаңартыңыз.') from None
    if len(ids)!=len(set(ids)) or len(enabled)!=len(set(enabled)) or set(ids)!={r.id for r in current['rows']} or not set(enabled)<=set(ids) or expected!=current['snapshot']:
        raise PolicyConflict('Настройки или список изменились. Обновите страницу и повторите. / Баптаулар немесе тізім өзгерді. Бетті жаңартып, қайталаңыз.')
    enabled=set(enabled)
    turn_on=[r.id for r in current['rows'] if r.id in enabled and not r.assessment_enabled]
    turn_off=[r.id for r in current['rows'] if r.id not in enabled and r.assessment_enabled]
    for wanted, ids in [(True,turn_on),(False,turn_off)]:
        if ids:
            await db.execute(update(Subject).where(Subject.id.in_(ids)).values(
                assessment_enabled=wanted,updated_at=func.now()))
    return len(turn_on)+len(turn_off)
