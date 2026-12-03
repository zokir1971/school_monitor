"""Configure the approved pilot: school 403 and all regional administrators. No DB writes."""
from __future__ import annotations
import argparse,asyncio,json,os,re,stat,sys,tempfile
from datetime import datetime
from pathlib import Path

VALUES={'ASSESSMENT_ENABLED':'true','SCHOOL_EDUCATION_ENABLED':'true',
        'RESTRICTED_MODULES_SUPERUSER_ONLY':'true','PILOT_SCHOOL_IDS':'403',
        'REGION_ADMIN_MODULES_ENABLED':'true'}

def updated_bytes(old):
    text=old.decode('utf-8-sig');newline='\r\n'if b'\r\n'in old else'\n'
    kept=[]
    for line in text.splitlines(keepends=True):
        match=re.match(r'^\s*(?:export\s+)?([A-Za-z_][A-Za-z_0-9]*)\s*=',line)
        if not match or match.group(1)not in VALUES:kept.append(line)
    result=''.join(kept)
    if result and not result.endswith(('\n','\r')):result+=newline
    result+=newline.join(k+'='+v for k,v in VALUES.items())+newline
    return (b'\xef\xbb\xbf'if old.startswith(b'\xef\xbb\xbf')else b'')+result.encode('utf-8')

async def configure(args):
    project=Path(args.project).resolve()
    if not(project/'app/core/feature_flags.py').is_file():raise RuntimeError('Specify the School Monitor project root')
    sys.path.insert(0,str(project))
    from app.core.feature_flags import FeatureSettings
    from app.db.session import engine
    from app.modules.org.models import School
    from sqlalchemy import select
    try:
        async with engine.connect()as conn:
            school=await conn.scalar(select(School.id).where(School.id==403))
        if school is None:raise RuntimeError('School 403 not found; no configuration changed')
    finally:await engine.dispose()
    path=project/'.env.features';old=path.read_bytes()if path.exists()else b''
    before=FeatureSettings(_env_file=path if path.exists()else None)
    desired={k:(v if k=='PILOT_SCHOOL_IDS'else v=='true')for k,v in VALUES.items()}
    after=FeatureSettings(_env_file=None,**desired)
    for key,value in VALUES.items():
        if key in os.environ:
            actual=FeatureSettings(_env_file=None).model_dump()[key]
            if actual!=desired[key]:raise RuntimeError('Conflicting process environment override: '+key)
    print(json.dumps({'school_id':403,'school_verified':True,'before':{k:before.model_dump()[k]for k in VALUES},
        'after':{k:after.model_dump()[k]for k in VALUES}},ensure_ascii=False,indent=2))
    data=updated_bytes(old)
    if not args.apply:print('CHECK ONLY: no files or database rows changed.');return
    if data==old:print('ALREADY CONFIGURED. Restart web/portal/worker processes if needed.');return
    folder=Path(args.backup_dir).resolve();folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    backup=folder/('pilot_features345_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.json')
    record={'path':str(path),'existed':path.exists(),'original_hex':old.hex()}
    with os.fdopen(os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w',encoding='utf-8')as stream:
        json.dump(record,stream);stream.flush();os.fsync(stream.fileno())
    mode=stat.S_IMODE(path.stat().st_mode)if path.exists()else 0o600
    fd,tmp=tempfile.mkstemp(dir=project,prefix='.env.features345-')
    try:
        with os.fdopen(fd,'wb')as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.chmod(tmp,mode);os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    print('Backup:',backup)
    print('CONFIGURED: school 403 and all region_admin accounts; other schools remain restricted. Database unchanged. Restart affected processes.')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--project',default='.')
    mode=parser.add_mutually_exclusive_group(required=True);mode.add_argument('--check',action='store_true');mode.add_argument('--apply',action='store_true')
    parser.add_argument('--backup-dir',default=str(Path.home()/'Downloads'))
    try:asyncio.run(configure(parser.parse_args()))
    except Exception as exc:print('STOPPED:',str(exc),file=sys.stderr);sys.exit(1)
