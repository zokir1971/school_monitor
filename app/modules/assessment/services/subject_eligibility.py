"""A separate NEW-work gate; never call from historical reads or result saving."""
from sqlalchemy import select
from app.modules.education.models import Subject

DISABLED = 'Предмет отключён для новых оцениваний. / Пән бойынша жаңа бағалау өшірілген.'

async def require_enabled(db, subject_ids, error_type=ValueError):
    ids = sorted(set(subject_ids))
    rows = (await db.execute(select(Subject.id, Subject.is_active, Subject.assessment_enabled).where(
        Subject.id.in_(ids)).order_by(Subject.id).with_for_update(read=True))).all()
    if not ids or {r.id for r in rows if r.is_active and r.assessment_enabled} != set(ids):
        raise error_type(DISABLED)

async def enabled_ids(db, ids):
    return set((await db.scalars(select(Subject.id).where(
        Subject.id.in_(set(ids)), Subject.is_active.is_(True), Subject.assessment_enabled.is_(True)))).all())

async def filter_subjects(db, subjects):
    allowed = await enabled_ids(db, [s.id for s in subjects])
    return [s for s in subjects if s.id in allowed]
