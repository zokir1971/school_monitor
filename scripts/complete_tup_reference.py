"""Check/apply portable TUP subject references locally or on a server. Never copies a database."""
import argparse,asyncio,gzip,json,os,sys
from pathlib import Path
from datetime import datetime

def save_json(path,data,compressed=False):
    path.parent.mkdir(parents=True,exist_ok=True)
    raw=json.dumps(data,ensure_ascii=False,indent=2,default=str).encode('utf-8')
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb')as stream:
        if compressed:
            with gzip.GzipFile(fileobj=stream,mode='wb')as zipped:zipped.write(raw)
        else:stream.write(raw)
        stream.flush();os.fsync(stream.fileno())

async def run(args):
    root=Path(args.project).resolve();sys.path.insert(0,str(root))
    if not(root/'app/modules/education/data/tup_subject_reference.json').is_file():raise RuntimeError('Install stage350 and run from the project root')
    from app.db.session import engine,async_session_maker
    from app.modules.education.services import subject_reference_bootstrap as service
    from app.modules.education.services.version_curriculum_rules import ensure,reference_lock
    from app.modules.education.models import CurriculumSubjectRule
    from sqlalchemy import select,text
    overrides=json.loads(Path(args.mapping).read_text(encoding='utf-8-sig'))if args.mapping else{}
    folder=Path(args.output_dir).resolve();stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    try:
        async with async_session_maker()as db:
            if args.apply:
                await reference_lock(db)
                if db.bind.dialect.name=='postgresql':await db.execute(text('LOCK TABLE subject_categories,subjects,curriculum_subject_rules IN SHARE ROW EXCLUSIVE MODE'))
            plan=await service.prepare(db,overrides)
            report=folder/('tup_reference350_check_'+stamp+'.json');save_json(report,plan)
            print(json.dumps(plan['summary'],ensure_ascii=False,indent=2));print('Report:',report,flush=True)
            if not args.apply:
                print('CHECK ONLY: database unchanged. Inspect conflicts/inactive entries, then use --apply.');return
            if plan['conflicts']or plan['inactive']:raise RuntimeError('Conflicts or inactive matches. Database unchanged; send the report.')
            old_rules=[dict(r)for r in(await db.execute(select(CurriculumSubjectRule.__table__).order_by(CurriculumSubjectRule.id))).mappings()]
            backup=folder/('tup_reference350_backup_'+stamp+'.json.gz')
            save_json(backup,dict(subjects=plan['existing_subjects'],categories=plan['existing_categories'],rules=old_rules,source_sha256=plan['source_sha256'],dataset_sha256=plan['dataset_sha256']),compressed=True)
            print('Backup:',backup,flush=True)
            result=await service.apply(db,plan)
            rules_created=await ensure(db)
            await db.commit()
            print(json.dumps(dict(state='COMMITTED',created_subjects=len(result['created_subject_ids']),metadata_fills=len(plan['updates']),created_version_rules=rules_created,school_assignments_changed=0),ensure_ascii=False,indent=2),flush=True)
    finally:await engine.dispose()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',default='.')
    mode=p.add_mutually_exclusive_group(required=True);mode.add_argument('--check',action='store_true');mode.add_argument('--apply',action='store_true')
    p.add_argument('--mapping');p.add_argument('--output-dir',default=str(Path.home()/'Downloads'))
    try:asyncio.run(run(p.parse_args()))
    except Exception as exc:print('STOPPED:',str(exc),file=sys.stderr);sys.exit(1)
