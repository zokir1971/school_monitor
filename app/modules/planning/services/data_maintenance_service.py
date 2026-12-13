"""Preview and explicit confirmation. The worker alone deletes data."""
from datetime import datetime, timedelta, timezone
import secrets
from sqlalchemy import text
from app.modules.planning.services.data_maintenance_policy import authorize, actor, finished, confirmation, MaintenanceError

TTL = timedelta(minutes=30)

def now(): return datetime.now(timezone.utc)

def public_operation(row):
    return {k: row[k] for k in ('id','actor_user_id','kind','state','academic_year','school_id','created_at','confirmed_at','updated_at','error_code','month_plan_id','calendar_year','month')}

async def choices(db, uid, kind, school_id=None):
    user = await authorize(db, uid, kind, school_id)
    sql = '''SELECT p.id,p.school_id,p.academic_year,p.status::text AS status,s.name AS school_name
             FROM school_plans p JOIN schools s ON s.id=p.school_id'''
    params = {}
    if kind in ('school_reset','month_reset'):
        sql += ' WHERE p.school_id=:sid'; params['sid'] = user['school_id']
    else:
        sql += " WHERE p.status::text='archived'"
    sql += ' ORDER BY p.academic_year DESC,s.name,p.id'
    rows = [dict(r) for r in (await db.execute(text(sql), params)).mappings()]
    return [r for r in rows if kind in ('school_reset','month_reset') or finished(r['academic_year'])]

async def create(db, uid, kind, year, selected=None, school_id=None):
    user = await authorize(db, uid, kind, school_id)
    plans = [p for p in await choices(db, uid, kind, school_id) if p['academic_year']==year or (year=='all' and kind=='archive_delete')]
    if selected is not None:
        ids=set(selected)
        if not ids or not ids.issubset({p['id'] for p in plans}):
            raise MaintenanceError('invalid')
        plans = [p for p in plans if p['id'] in ids]
    if not plans:
        raise MaintenanceError('empty')
    if kind=='school_reset' and len(plans)!=1:
        raise MaintenanceError('invalid')
    # Limit abandoned previews per actor without affecting already executing jobs.
    await db.execute(text("UPDATE planning_data_operations SET state='expired',updated_at=:now WHERE actor_user_id=:uid AND state IN ('preparing','ready')"), {'now':now(),'uid':uid})
    oid=secrets.token_hex(16)
    await db.execute(text('''INSERT INTO planning_data_operations
        (id,actor_user_id,kind,state,academic_year,school_id,created_at,updated_at)
        VALUES (:id,:uid,:kind,'preparing',:year,:sid,:now,:now)'''),
        {'id':oid,'uid':uid,'kind':kind,'year':year,'sid':user['school_id'] if kind=='school_reset' else None,'now':now()})
    for p in plans:
        await db.execute(text('''INSERT INTO planning_data_operation_items
            (operation_id,plan_id,school_id,school_name,academic_year,state,summary,updated_at)
            VALUES (:oid,:pid,:sid,:name,:year,'preparing','{}'::jsonb,:now)'''),
            {'oid':oid,'pid':p['id'],'sid':p['school_id'],'name':p['school_name'],'year':p['academic_year'],'now':now()})
    return oid

async def load(db, uid, oid, lock=False, allow_super_read=False):
    row = (await db.execute(text('SELECT * FROM planning_data_operations WHERE id=:id' + (' FOR UPDATE' if lock else '')), {'id':oid})).mappings().first()
    if not row:
        raise MaintenanceError('forbidden')
    viewer=await actor(db,uid)
    if row['actor_user_id']!=uid:
        if not allow_super_read or viewer['role']!='superuser':
            raise MaintenanceError('forbidden')
    else:
        await authorize(db, uid, row['kind'], row['school_id'])
    result=public_operation(row)
    items=[dict(r) for r in (await db.execute(text('''SELECT id,plan_id,school_id,school_name,academic_year,state,summary,
            error_code,backup_expires_at,backup_purged_at,replacement_month_plan_id FROM planning_data_operation_items WHERE operation_id=:id ORDER BY id'''), {'id':oid})).mappings()]
    result['items']=items
    result['done']=sum(i['state']=='done' for i in items)
    result['failed']=sum(i['state']=='failed' for i in items)
    return result

async def confirm(db, uid, oid, password, phrase, lang):
    from starlette.concurrency import run_in_threadpool
    from app.core.security import verify_password
    op=await load(db,uid,oid,lock=True)
    if op['state']!='ready' or now()-op['updated_at']>TTL:
        raise MaintenanceError('expired')
    if not secrets.compare_digest(str(phrase).strip().encode(), confirmation(op['kind'],op['academic_year'],lang,op['month']).encode()):
        raise MaintenanceError('phrase')
    user=await actor(db,uid)
    if not isinstance(password,str) or len(password)>1024 or not await run_in_threadpool(verify_password,password,user['password_hash']):
        raise MaintenanceError('password')
    await db.execute(text("UPDATE planning_data_operations SET state='queued',confirmed_at=:now,updated_at=:now WHERE id=:id"), {'id':oid,'now':now()})

async def month_choice(db, uid, mid, school_id=None):
    user=await authorize(db,uid,'month_reset',school_id)
    row=(await db.execute(text("""SELECT m.id AS month_plan_id,m.year AS calendar_year,m.month,m.status::text AS month_status,
        p.id,p.school_id,p.academic_year,p.status,s.name AS school_name
        FROM school_month_plans m JOIN school_plans p ON p.id=m.school_plan_id JOIN schools s ON s.id=p.school_id
        WHERE m.id=:mid AND p.school_id=:sid"""),{'mid':mid,'sid':user['school_id']})).mappings().first()
    if not row:raise MaintenanceError('forbidden')
    from app.modules.planning.services.data_maintenance_policy import validate_plan
    await validate_plan(db,uid,'month_reset',dict(row))
    return dict(row)

async def create_month(db, uid, mid, school_id=None):
    chosen=await month_choice(db,uid,mid,school_id)
    # Reuse exactly the same actor/plan scope and bounded preview creation.
    oid=await create(db,uid,'school_reset',chosen['academic_year'],[chosen['id']],school_id=chosen['school_id'])
    await db.execute(text("""UPDATE planning_data_operations SET kind='month_reset',month_plan_id=:mid,
        calendar_year=:year,month=:month WHERE id=:id"""),
        {'id':oid,'mid':mid,'year':chosen['calendar_year'],'month':chosen['month']})
    return oid
