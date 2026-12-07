"""Scoped file quarantine with shared-reference checks and verified copies."""
import asyncio
import json
import shutil
from pathlib import Path
from app.modules.planning.services.data_maintenance_scope import (q, table, digest, decode, sha, write, FILE_FIELDS, embedded_paths)
from app.modules.planning.services.data_maintenance_policy import MaintenanceError
class Files:
    def __init__(self, settings, project):
        import boto3
        from botocore.config import Config
        backend = decode(getattr(settings.STORAGE_BACKEND, 'value', settings.STORAGE_BACKEND))
        if backend not in {'s3', 'local'}:
            raise MaintenanceError('storage')
        self.client = None if backend == 'local' else boto3.client('s3', endpoint_url=settings.S3_ENDPOINT_URL,
            aws_access_key_id=settings.S3_ACCESS_KEY, aws_secret_access_key=settings.S3_SECRET_KEY,
            region_name=settings.S3_REGION, verify=settings.S3_VERIFY_SSL,
            config=Config(signature_version='s3v4', s3={'addressing_style': 'path'},
                          connect_timeout=5, read_timeout=20, retries={'max_attempts': 2}))
        self.bucket = settings.S3_BUCKET
        self.project = project.resolve()
        self.local_root = Path(settings.STORAGE_LOCAL_ROOT).resolve()

    def normal(self, value):
        value = value.strip().replace('\\', '/')
        if not value or value.startswith('data:'):
            return None
        if value.startswith(('http:', 'https:', 's3:')):
            raise RuntimeError('Unresolved URL file reference; inspect privately before resetting')
        value = value.lstrip('/')
        if '..' in value.split('/') or ':' in value:
            raise RuntimeError('Unresolved/unsafe file path')
        if not value.startswith(('schools/', 'media/', 'uploads/', 'storage/')):
            raise RuntimeError('Unknown file reference prefix; no deletion')
        return value

    def head(self, key):
        from botocore.exceptions import ClientError
        if self.client is None:
            return None
        try:
            h = self.client.head_object(Bucket=self.bucket, Key=key)
            return {'bytes': h['ContentLength'], 'etag': h['ETag'], 'version': h.get('VersionId')}
        except ClientError as exc:
            if str(exc.response.get('Error', {}).get('Code')) in ('404', 'NoSuchKey', 'NotFound'):
                return None
            raise

    def inventory(self, root, data):
        keys = set()
        for records in data.values():
            for row in records.values():
                for field in FILE_FIELDS:
                    value = row.get(field)
                    if not isinstance(value, str) or not value.strip():
                        continue
                    if field == 'lesson_plan_filename' and '/' not in value and '\\' not in value:
                        continue  # display label, not a stored object path
                    key = self.normal(value)
                    if key:
                        keys.add(key)
                for field in ('schema_json', 'algorithm_parameters', 'custom_content_html', 'custom_content_text'):
                    for value in embedded_paths(row.get(field)):
                        keys.add(self.normal(value))
        prefix = (f'schools/region-{root["region_id"]}/district-{root["district_id"]}/'
                  f'school-{root["school_id"]}/academic-year-{root["academic_year"]}/school-plan-{root["id"]}/')
        prefixes=[prefix]
        if root.get('month_plan_id') is not None:
            from app.core.storage.enums import StorageCategory
            prefixes=[prefix+category.value+f'/month-item-{row["id"]}/'
                      for row in data.get('school_month_plan_items',{}).values()
                      for category in (StorageCategory.TASK_REPORT,StorageCategory.FINAL_DOCUMENT)]
        if self.client is not None:
            for prefix in prefixes:
              for page in self.client.get_paginator('list_objects_v2').paginate(Bucket=self.bucket, Prefix=prefix):
                keys.update(o['Key'] for o in page.get('Contents', []))
        else:
            for base in (self.project, self.local_root):
              for prefix in prefixes:
                folder = base / prefix
                if folder.is_dir():
                    keys.update(p.relative_to(base).as_posix() for p in folder.rglob('*') if p.is_file())
        manifest = []
        for key in sorted(keys):
            record = {'key': key, 's3': self.head(key), 'local': []}
            candidates = {self.project / key, self.local_root / key}
            if key.startswith('storage/'):
                candidates.add(self.local_root / key[len('storage/'):])
            for candidate in sorted(candidates):
                resolved = candidate.resolve()
                if not any(resolved.is_relative_to(base) for base in (self.project, self.local_root)):
                    raise RuntimeError('Local file escapes storage roots')
                if candidate.is_file():
                    if candidate.absolute() != resolved:
                        raise MaintenanceError('storage')
                    record['local'].append({'path': str(resolved), 'bytes': resolved.stat().st_size,
                                             'sha256': sha(resolved)})
            manifest.append(record)
        return manifest

    def backup(self, manifest, directory):
        objects = directory / 'files'
        objects.mkdir(mode=0o700)
        for record in manifest:
            for obj in record['local']:
                dest = objects / ('local_' + digest(obj['path']))
                shutil.copy2(obj['path'], dest)
                if sha(dest) != obj['sha256']:
                    raise RuntimeError('Local backup checksum mismatch')
                obj['backup'] = str(dest)
            if record['s3']:
                dest = objects / ('s3_' + digest(record['key']))
                response = self.client.get_object(Bucket=self.bucket, Key=record['key'],
                                                   IfMatch=record['s3']['etag'])
                body = response['Body']
                try:
                    with dest.open('wb') as stream:
                        for part in iter(lambda: body.read(1024 * 1024), b''):
                            stream.write(part)
                finally:
                    body.close()
                if dest.stat().st_size != record['s3']['bytes']:
                    raise RuntimeError('S3 backup size mismatch')
                record['s3'].update(backup=str(dest), sha256=sha(dest),
                    content_type=response.get('ContentType'), metadata=response.get('Metadata', {}))

    def cleanup(self, manifest, journal):
        failures = 0
        for record in manifest:
            if record['shared']:
                record['cleanup'] = 'SHARED_PRESERVED'
                continue
            try:
                for obj in record['local']:
                    path = Path(obj['path'])
                    if path.exists():
                        if sha(path) != obj['sha256'] or sha(obj['backup']) != obj['sha256']:
                            raise RuntimeError('Local source or backup changed')
                        path.unlink()
                if record['s3']:
                    current = self.head(record['key'])
                    if current:
                        expected = record['s3']
                        if current['etag'] != expected['etag'] or current['version'] != expected['version']:
                            raise RuntimeError('S3 source changed')
                        if sha(expected['backup']) != expected['sha256']:
                            raise RuntimeError('S3 backup changed')
                        # A versioned bucket retains its old version; never purge versions.
                        self.client.delete_object(Bucket=self.bucket, Key=record['key'])
                        if self.head(record['key']) is not None:
                            raise RuntimeError('S3 key still visible after deletion')
                record['cleanup'] = 'QUARANTINED_IN_BACKUP'
            except Exception as exc:
                record['cleanup'] = 'PENDING_' + type(exc).__name__
                failures += 1
            write(journal, manifest)
        write(journal, manifest)
        return failures

def application_reference_tables(names):
    # Application models are registered by app.db.session before the worker starts.
    # Ad-hoc SQL snapshots are not live application references, even if stored in public.
    from app.db.base import Base
    managed={t.name for t in Base.metadata.tables.values() if t.schema in (None,'public')}
    required={'task_execution_documents','lesson_observation_reports',
              'checking_notebooks_reports','school_task_reviews','user_report_templates'}
    if not required.issubset(managed):
        raise MaintenanceError('schema')
    return sorted(set(names)&managed)

async def shared_files(db, names, selected, manifest):
    from sqlalchemy import text
    if not manifest:
        return
    references=application_reference_tables(names)
    # Stop before scanning if a live table cannot be read in full. Never ignore
    # missing privileges or RLS on working tables and assume the file is unshared.
    denied=await db.execute(text("""
        SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname=ANY(CAST(:tables AS text[]))
          AND (NOT has_schema_privilege(n.oid,'USAGE')
               OR NOT has_table_privilege(c.oid,'SELECT') OR row_security_active(c.oid))
    """), {'tables':references})
    if denied.first():
        raise MaintenanceError('file_access')
    shared = set()
    keys = [r['key'] for r in manifest]
    for name in references:
        # JSON escapes stored Windows backslashes. URLs and nested JSON are also checked.
        sql = f'''SELECT DISTINCT k FROM {table(name)} t
                  CROSS JOIN unnest(CAST(:keys AS text[])) k
                  WHERE NOT(t.ctid::text = ANY(CAST(:ids AS text[])))
                    AND strpos(replace(to_jsonb(t)::text, chr(92)||chr(92), '/'), k)>0'''
        shared.update((await db.execute(text(sql), {'keys': keys, 'ids': sorted(selected.get(name, set()))})).scalars())
    for record in manifest:
        record['shared'] = record['key'] in shared
