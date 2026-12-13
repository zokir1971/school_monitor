"""Authorization and date boundaries, independently enforced by web and worker."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
import re
from sqlalchemy import text

class MaintenanceError(ValueError):
    pass

def today():
    return datetime.now(ZoneInfo('Asia/Qyzylorda')).date()

def finished(year, on=None):
    if not re.fullmatch(r'\d{4}-\d{4}', str(year)):
        return False
    start, end = map(int, year.split('-'))
    return 2000 <= start <= 2199 and end == start + 1 and (on or today()) > date(end, 6, 30)

def confirmation(kind, year, language='ru', month=None):
    if kind=='month_reset':
        return ('СБРОСИТЬ ' if language=='ru' else 'АЙДЫ ЖОЮ ') + f'{year} / {int(month):02d}'
    if kind == 'archive_delete' and year == 'all':
        return 'УДАЛИТЬ АРХИВЫ' if language == 'ru' else 'МҰРАҒАТТАРДЫ ЖОЮ'
    return ('УДАЛИТЬ ' if language == 'ru' else 'ЖОЮ ') + year

async def actor(db, uid):
    row = (await db.execute(text('SELECT id,role,school_id,is_active,password_hash FROM users WHERE id=:id'), {'id': uid})).mappings().first()
    if not row or not row['is_active']:
        raise MaintenanceError('forbidden')
    return dict(row)

async def primary_admin_id(db, sid):
    # Old registration records remain authoritative after the delegation feature.
    return (await db.execute(text('''
        SELECT u.id FROM registration_code_uses x
        JOIN registration_codes c ON c.id=x.code_id
        JOIN users u ON u.id=x.used_by_user_id
        WHERE c.school_id=:sid AND c.target_role::text='school_admin'
          AND u.school_id=:sid AND u.role::text='school_admin' AND u.is_active
        ORDER BY x.used_at,x.id,u.id LIMIT 1
    '''), {'sid': sid})).scalar_one_or_none()

async def authorize(db, uid, kind, sid=None):
    user = await actor(db, uid)
    if kind == 'archive_delete':
        if user['role'] != 'superuser':
            raise MaintenanceError('forbidden')
    elif kind in ('school_reset','month_reset'):
        if user['role'] == 'superuser':
            if type(sid) is not int or sid <= 0:raise MaintenanceError('forbidden')
            return dict(user, school_id=sid)
        if (user['role'] != 'school_admin' or not user['school_id'] or
                (sid is not None and user['school_id'] != sid) or
                await primary_admin_id(db, user['school_id']) != uid):
            raise MaintenanceError('primary_only')
    else:
        raise MaintenanceError('invalid')
    return user

async def validate_plan(db, uid, kind, plan, lock=False):
    if lock:
        await db.execute(text('SELECT id FROM users WHERE id=:id FOR SHARE'),{'id':uid})
    user = await authorize(db, uid, kind, plan['school_id'])
    row = (await db.execute(text('''SELECT id,school_id,academic_year,status::text AS status
          FROM school_plans WHERE id=:id''' + (' FOR UPDATE' if lock else '')), {'id': plan['id']})).mappings().first()
    if not row or row['school_id'] != plan['school_id'] or row['academic_year'] != plan['academic_year']:
        raise MaintenanceError('stale')
    if kind == 'archive_delete' and (row['status'] != 'archived' or not finished(row['academic_year'])):
        raise MaintenanceError('current_year')
    if kind == 'school_reset' and row['school_id'] != user['school_id']:
        raise MaintenanceError('forbidden')
    if kind=='month_reset':
        m=(await db.execute(text('SELECT id,school_plan_id,year,month,status::text AS status FROM school_month_plans WHERE id=:mid'+(' FOR UPDATE' if lock else '')),{'mid':plan['month_plan_id']})).mappings().first()
        if not m or m['school_plan_id']!=row['id'] or m['year']!=plan['calendar_year'] or m['month']!=plan['month']:
            raise MaintenanceError('stale')
        from app.utils.calendar_weeks import calc_year_from_academic
        if row['status']!='active' or m['status'] not in ('draft','active') or calc_year_from_academic(row['academic_year'],m['month'])!=m['year']:
            raise MaintenanceError('current_month')
    return dict(row)
