"""Resumable single-worker maintenance queue; never stops the application service."""
import asyncio
from datetime import timedelta
import json
import logging
import os
from pathlib import Path
import shutil
from sqlalchemy import text
from app.modules.planning.services import data_maintenance_scope as Scope
from app.modules.planning.services.data_maintenance_files import Files, shared_files
from app.modules.planning.services.data_maintenance_policy import validate_plan, MaintenanceError
from app.modules.planning.services.data_maintenance_service import now, TTL

logger=logging.getLogger(__name__)
RETENTION=timedelta(days=7)


def backup_root():
    project=Path.cwd().resolve()
    root=Path(os.environ.get('PLANNING_DATA_BACKUP_ROOT') or project.parent/'school_monitor_backups'/'planning_data').resolve()
    return root


def item_folder(op, item):
    # Both components originate in our DB, never from a request path.
    if not __import__('re').fullmatch('[0-9a-f]{32}',op['id']) or type(item['id']) is not int:
        raise MaintenanceError('backup')
    return backup_root()/op['id']/str(item['id'])


def private_folder(folder):
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    if folder.is_symlink() or not folder.resolve().is_relative_to(backup_root()):
        raise MaintenanceError('backup')
    if os.name!='nt':folder.chmod(0o700)

async def set_item(db, iid, state, error=None):
    await db.execute(text('UPDATE planning_data_operation_items SET state=:state,error_code=:error,updated_at=:now WHERE id=:id'), {'id':iid,'state':state,'error':error,'now':now()})

def file_summary(manifest):
    return {'references':len(manifest),'s3':sum(bool(r['s3'])for r in manifest),
            'local':sum(len(r['local'])for r in manifest),'shared':sum(r['shared']for r in manifest),
            'missing':sum(not r['s3'] and not r['local']for r in manifest),
            'bytes':sum((r['s3']['bytes'] if r['s3'] else 0)+sum(f['bytes']for f in r['local'])for r in manifest),
            'unshared_bytes':sum((r['s3']['bytes'] if r['s3'] else 0)+sum(f['bytes']for f in r['local'])for r in manifest if not r['shared'])}

def preview_stamp(root,data,fks,manifest):
    return Scope.digest({'scope':Scope.fingerprint(root,data,fks),'files':manifest})

async def process_item(db, op, item, settings):
    expected={'id':item['plan_id'],'school_id':item['school_id'],'academic_year':item['academic_year']}
    if op['kind']=='month_reset':
        expected.update(month_plan_id=op['month_plan_id'],calendar_year=op['calendar_year'],month=op['month'])
    if op['state']=='preparing':
        async with db.begin():
            await db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            await validate_plan(db,op['actor_user_id'],op['kind'],expected)
            names,fks=await Scope.metadata(db)
            root,selected,data=await Scope.scope(db,names,fks,expected)
            storage=Files(settings,Path.cwd())
            manifest=await asyncio.to_thread(storage.inventory,root,data)
            await shared_files(db,names,selected,manifest)
            stamp=preview_stamp(root,data,fks,manifest)
            report=Scope.summary(data)
            report['files']=file_summary(manifest)
            if op['kind']=='month_reset':report['preserved_reviews']=root['preserved_review_count']
            await db.execute(text("UPDATE planning_data_operation_items SET state='ready',fingerprint=:fp,summary=CAST(:summary AS jsonb),updated_at=:now WHERE id=:id"),
                             {'id':item['id'],'fp':stamp,'summary':json.dumps(report),'now':now()})
        return
    if item['state']!='cleanup_pending':
        # Delete and audit transition commit together; a crash before commit is resumable.
        async with db.begin():
            await db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            await db.execute(text("SET LOCAL lock_timeout='10s'"))
            await validate_plan(db,op['actor_user_id'],op['kind'],expected,lock=True)
            names,fks=await Scope.metadata(db)
            root,selected,data=await Scope.scope(db,names,fks,expected,lock=True)
            # Custom deletion triggers need an explicit review rather than assumptions.
            triggers=await db.execute(text('''SELECT c.relname FROM pg_trigger t
                JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE NOT t.tgisinternal AND (t.tgtype & 8)<>0 AND n.nspname='public'
                AND c.relname=ANY(CAST(:tables AS text[]))'''),{'tables':list(selected)})
            if triggers.first():raise MaintenanceError('schema')
            storage=Files(settings,Path.cwd())
            manifest=await asyncio.to_thread(storage.inventory,root,data)
            await shared_files(db,names,selected,manifest)
            if preview_stamp(root,data,fks,manifest)!=item['fingerprint']:
                raise MaintenanceError('stale')
            folder=item_folder(op,item)
            # Incomplete copies from a crashed uncommitted attempt are never mistaken for a completed backup.
            if folder.exists():
                old=folder/'backup_complete.json'
                if old.exists():
                    # A committed item is always cleanup_pending, so this is an uncommitted previous copy.
                    pass
                await asyncio.to_thread(shutil.rmtree,folder)
            private_folder(folder)
            required=file_summary(manifest)['bytes']+len(Scope.canonical(data).encode())*2+16*1024*1024
            if shutil.disk_usage(folder).free<required+256*1024*1024:
                raise MaintenanceError('space')
            await asyncio.to_thread(storage.backup,manifest,folder)
            Scope.write(folder/'rows.json', {name:list(rows.values()) for name,rows in data.items()})
            Scope.write(folder/'schema.json', {'fks':fks,'root':root})
            Scope.write(folder/'files.json', manifest)
            Scope.write(folder/'backup_complete.json',{'fingerprint':item['fingerprint'],'created_at':now().isoformat()})
            await db.execute(text('DELETE FROM report_signature_tokens WHERE ctid::text=ANY(CAST(:ids AS text[]))'), {'ids':sorted(selected.get('report_signature_tokens',set()))})
            replacement=None
            if op['kind']=='month_reset':
                # Shared reviews are not selected and remain byte-for-byte unchanged.
                await db.execute(text('DELETE FROM school_task_reviews WHERE ctid::text=ANY(CAST(:ids AS text[]))'),{'ids':sorted(selected.get('school_task_reviews',set()))})
                result=await db.execute(text('DELETE FROM school_month_plans WHERE id=:month_plan_id AND school_plan_id=:id AND year=:calendar_year AND month=:month'),expected)
            else:
                result=await db.execute(text('DELETE FROM school_plans WHERE id=:id AND school_id=:school_id AND academic_year=:academic_year'), expected)
            if result.rowcount!=1:raise MaintenanceError('stale')
            for name,tids in selected.items():
                remaining=(await db.execute(text(f'SELECT count(*) FROM {Scope.table(name)} WHERE ctid::text=ANY(CAST(:ids AS text[]))'),{'ids':sorted(tids)})).scalar_one()
                if remaining:raise MaintenanceError('schema')
            if op['kind']=='month_reset':replacement=await recreate_month(db,expected)
            report=Scope.summary(data)
            report['files']=file_summary(manifest)
            if op['kind']=='month_reset':report['preserved_reviews']=root['preserved_review_count']
            await db.execute(text('''UPDATE planning_data_operation_items SET state='cleanup_pending',backup_path=:path,
                backup_expires_at=:expires,replacement_month_plan_id=:replacement,summary=CAST(:summary AS jsonb),updated_at=:now,error_code=NULL WHERE id=:id'''),
                {'id':item['id'],'path':str(folder),'expires':now()+RETENTION,'summary':json.dumps(report),'replacement':replacement,'now':now()})
        item=dict(item,backup_path=str(folder))
    # This phase runs only after deletion/audit commit. It is repeatable after a restart.
    folder=item_folder(op,item)
    if str(folder)!=item['backup_path'] or not (folder/'backup_complete.json').is_file():
        raise MaintenanceError('backup')
    manifest=json.loads((folder/'files.json').read_text(encoding='utf-8'))
    storage=Files(settings,Path.cwd())
    # Recheck references: another operation may have created a new use after commit.
    async with db.begin():
        names,_=await Scope.metadata(db)
        await shared_files(db,names,{},manifest)
    failures=await asyncio.to_thread(storage.cleanup,manifest,folder/'cleanup.json')
    async with db.begin():
        await set_item(db,item['id'],'cleanup_pending' if failures else 'done','storage' if failures else None)

async def purge_uncommitted_copies(db):
    # A failed/cancelled attempt can leave a private copy while its SQL deletion rolled back.
    # Only audited, noncommitted items older than the retention window are eligible.
    async with db.begin():
        rows=[dict(r)for r in (await db.execute(text("SELECT i.*,o.state AS operation_state FROM planning_data_operation_items i\n            JOIN planning_data_operations o ON o.id=i.operation_id\n            WHERE i.backup_path IS NULL AND i.updated_at<:cutoff\n            AND i.state IN ('failed','ready','running')\n            AND o.state IN ('failed','partial','expired')"),{'cutoff':now()-RETENTION})).mappings()]
    for item in rows:
        folder=item_folder({'id':item['operation_id']},item)
        if folder.exists():await asyncio.to_thread(shutil.rmtree,folder)

async def purge_expired(db):
    async with db.begin():
        rows=[dict(r)for r in (await db.execute(text('''SELECT i.*,o.id AS oid FROM planning_data_operation_items i
             JOIN planning_data_operations o ON o.id=i.operation_id
             WHERE i.state='done' AND i.backup_purged_at IS NULL AND i.backup_expires_at<:now'''),{'now':now()})).mappings()]
    for item in rows:
        folder=item_folder({'id':item['oid']},item)
        if str(folder)!=item['backup_path']:continue
        if folder.exists():await asyncio.to_thread(shutil.rmtree,folder)
        async with db.begin():
            await db.execute(text('UPDATE planning_data_operation_items SET backup_purged_at=:now,backup_path=NULL WHERE id=:id'),{'id':item['id'],'now':now()})

async def tick(engine,settings,budget=10):
    async with engine.connect() as db:
        acquired=(await db.execute(text('SELECT pg_try_advisory_lock(425,1)'))).scalar_one()
        await db.commit()
        if not acquired:return
        try:
            async with db.begin():
                await db.execute(text("UPDATE planning_data_operations SET state='expired',updated_at=:now WHERE state IN ('preparing','ready') AND updated_at<:cutoff"),{'now':now(),'cutoff':now()-TTL})
                operations=[dict(r)for r in (await db.execute(text("SELECT * FROM planning_data_operations WHERE state IN ('preparing','queued','running') ORDER BY created_at"))).mappings()]
            for op in operations:
                if budget<=0:break
                async with db.begin():
                    items=[dict(r)for r in (await db.execute(text('SELECT * FROM planning_data_operation_items WHERE operation_id=:id ORDER BY id'),{'id':op['id']})).mappings()]
                for item in items:
                    eligible=(op['state']=='preparing' and item['state']=='preparing') or (op['state'] in ('queued','running') and item['state'] in ('ready','running','cleanup_pending'))
                    if not eligible or budget<=0:continue
                    budget-=1
                    try:
                        if op['state']!='preparing' and item['state']!='cleanup_pending':
                            async with db.begin():
                                await set_item(db,item['id'],'running')
                                await db.execute(text("UPDATE planning_data_operations SET state='running',updated_at=:now WHERE id=:id"),{'id':op['id'],'now':now()})
                        await process_item(db,op,item,settings)
                    except asyncio.CancelledError:raise
                    except Exception as exc:
                        await db.rollback()
                        # Never persist/log SQL parameters, credentials or row contents.
                        code=str(exc)if isinstance(exc,MaintenanceError)else 'storage' if isinstance(exc,(OSError,ValueError))else 'failed'
                        if code not in {'forbidden','primary_only','stale','cross_scope','schema','storage','backup','current_year','current_month','space','file_access'}:code='failed'
                        logger.warning('Planning maintenance item %s failed: %s',item['id'],code)
                        async with db.begin():
                            current=(await db.execute(text('SELECT state FROM planning_data_operation_items WHERE id=:id'),{'id':item['id']})).scalar_one()
                            await set_item(db,item['id'],'cleanup_pending' if current=='cleanup_pending' else 'failed',code)
                async with db.begin():
                    states=list((await db.execute(text('SELECT state FROM planning_data_operation_items WHERE operation_id=:id'),{'id':op['id']})).scalars())
                    if op['state']=='preparing':
                        state='preparing' if 'preparing'in states else 'failed' if 'failed'in states else 'ready'
                    else:
                        state='running' if any(s in ('ready','running','cleanup_pending')for s in states) else 'partial' if 'failed'in states and 'done'in states else 'failed' if 'failed'in states else 'completed'
                    await db.execute(text('UPDATE planning_data_operations SET state=:state,updated_at=:now WHERE id=:id AND state NOT IN (\'expired\')'),{'state':state,'now':now(),'id':op['id']})
            await purge_expired(db)
            await purge_uncommitted_copies(db)
        finally:
            await db.rollback()
            await db.execute(text('SELECT pg_advisory_unlock(425,1)'))
            await db.commit()

async def loop():
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool
    from app.core.config import get_settings
    settings=get_settings()
    engine=create_async_engine(settings.DATABASE_URL,poolclass=NullPool)
    try:
        while True:
            try:await tick(engine,settings)
            except asyncio.CancelledError:raise
            except Exception:
                logger.warning('Planning maintenance queue unavailable; next attempt in 15 seconds')
            await asyncio.sleep(15)
    finally:await engine.dispose()


async def recreate_month(db, expected):
    """Join the worker's existing transaction; draft creation cannot commit separately."""
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.modules.planning.services.month_plan_builder import MonthPlanBuilder
    mid=(await db.execute(text("""INSERT INTO school_month_plans(school_plan_id,year,month,status)
        VALUES (:id,:calendar_year,:month,'draft') RETURNING id"""),expected)).scalar_one()
    async with AsyncSession(bind=db,expire_on_commit=False) as session:
        await MonthPlanBuilder.build_items(session,school_plan_id=expected['id'],month_plan_id=mid,month=expected['month'])
        await session.flush()
    return mid
