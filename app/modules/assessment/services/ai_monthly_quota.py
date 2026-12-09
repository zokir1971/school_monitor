"""Atomic monthly quota. Callers commit reservation before contacting the provider.

A failed call releases its reservation. Saving any recovered card consumes the
same operation once. Used entries are never refunded by removing bank items.
No connection is retained while the external provider is running.
"""
from datetime import timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select, func, and_
from app.modules.users.models import User
from app.modules.assessment.models_ai_usage import AIGenerationUsage as Usage, UserAIMonthlyLimit as Limit

DEFAULT_LIMIT = 20
LEASE = timedelta(minutes=15)


class AIQuotaExceeded(ValueError):
    code = 'monthly_ai_limit'


def month_start(now):
    return now.astimezone(ZoneInfo('Asia/Qyzylorda')).date().replace(day=1)


async def clock(db):
    return (await db.execute(select(func.clock_timestamp()))).scalar_one()


async def status(db, user_id, *, now=None):
    now = now or await clock(db)
    period = month_start(now)
    maximum = await db.get(Limit, user_id)
    limit = maximum.monthly_limit if maximum else DEFAULT_LIMIT
    used, pending = (await db.execute(select(
        func.count().filter(Usage.state == 'used'),
        func.count().filter(and_(Usage.state == 'reserved', Usage.lease_until > now)),
    ).where(Usage.user_id == user_id, Usage.period_start == period))).one()
    return dict(limit=limit, used=used, reserved=pending,
                remaining=max(0, limit-used-pending), period=period.strftime('%m.%Y'))


async def lock_user(db, user_id):
    user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
    if user is None or not user.is_active:
        raise ValueError('Пользователь неактивен. / Пайдаланушы белсенді емес.')
    return user


async def reserve(db, user_id, operation_key, *, now=None):
    await lock_user(db, user_id)
    now = now or await clock(db)
    row = await db.get(Usage, operation_key, populate_existing=True)
    if row is not None and row.user_id != user_id:
        raise ValueError('Generation owner mismatch.')
    if row is not None and (row.state == 'used' or row.state == 'reserved' and row.lease_until > now):
        return row
    budget = await status(db, user_id, now=now)
    if budget['remaining'] <= 0:
        raise AIQuotaExceeded('Достигнут месячный лимит AI: '+str(budget['limit'])+
            '. Создание вручную и задания из банка доступны. / AI айлық шегі: '+str(budget['limit'])+
            '. Қолмен құру және банк тапсырмалары қолжетімді.')
    if row is None:
        row = Usage(operation_key=operation_key, user_id=user_id)
        db.add(row)
    row.period_start=month_start(now)
    row.state='reserved'
    row.lease_until=now+LEASE
    row.updated_at=now
    await db.flush()
    return row


async def consume(db, user_id, operation_key, *, now=None):
    row = await reserve(db, user_id, operation_key, now=now)
    row.state='used'
    row.updated_at=now or await clock(db)
    await db.flush()


async def release(db, user_id, operation_key):
    await lock_user(db, user_id)
    row = await db.get(Usage, operation_key, populate_existing=True)
    if row and row.user_id == user_id and row.state == 'reserved':
        row.state='released'
        row.updated_at=await clock(db)
        await db.flush()


async def set_limit(db, actor_id, user_id, monthly_limit):
    # Fresh database role check; never trust a posted actor role.
    actor=await db.get(User,actor_id,populate_existing=True)
    if actor is None or not actor.is_active or getattr(actor.role,'value',actor.role)!='superuser':
        raise PermissionError('Только суперадминистратор. / Тек суперәкімші.')
    if type(monthly_limit) is not int or not 0 <= monthly_limit <= 1000:
        raise ValueError('Лимит: целое число от 0 до 1000. / Шек: 0–1000 бүтін сан.')
    await lock_user(db,user_id)
    row=await db.get(Limit,user_id,populate_existing=True)
    if row is None:
        row=Limit(user_id=user_id);db.add(row)
    row.monthly_limit=monthly_limit;row.changed_by=actor_id;row.updated_at=await clock(db)
    await db.flush()
