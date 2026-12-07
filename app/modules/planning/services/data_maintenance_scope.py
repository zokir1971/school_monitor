"""FK-bound deletion scope. SQL identifiers originate only from PostgreSQL metadata."""
import hashlib
import json
import re
from pathlib import Path
from app.modules.planning.services.data_maintenance_policy import MaintenanceError
ALLOWED = set('''school_plans school_plan_rows_4 school_plan_rows_11
school_plan_row11_assignees school_plan_row11_responsibles
school_plan_row_11_required_documents school_plan_row_11_review_places
school_month_plans school_month_plan_items school_month_plan_notifications
school_month_plan_internal_notices school_month_plan_item_assignees
school_month_plan_item_executions school_month_plan_item_review_places
school_month_plan_item_review_results school_task_reviews task_execution_data
task_execution_documents task_execution_selected_reports task_selected_report_assignments
lesson_observation_reports checking_notebooks_reports report_signature_tokens
assessment_task_links'''.split())
FILE_FIELDS = {'file_path', 'protocol_file_path', 'pdf_file', 'pdf_signed_file',
               'qr_file', 'object_key', 'lesson_plan_filename'}

def embedded_paths(value):
    """Embedded report images/attachments, including JSON and HTML fields."""
    if isinstance(value, dict):
        for child in value.values():
            yield from embedded_paths(child)
    elif isinstance(value, list):
        for child in value:
            yield from embedded_paths(child)
    elif isinstance(value, str) and not value.startswith('data:'):
        yield from re.findall(r'''(?:schools|uploads|media|storage)/[^\s<>"'?#&]+''', value.replace('\\', '/'))

def q(value):
    return '"' + value.replace('"', '""') + '"'

def table(name):
    return q('public') + '.' + q(name)

def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str)

def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def write(path, value):
    path = Path(path)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    temp.replace(path)

def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(part)
    return h.hexdigest()

def decode(value):
    return value.decode() if isinstance(value, bytes) else str(value)

def json_row(value):
    return json.loads(value) if isinstance(value, str) else value

def tokens_for_reports(rows, report_type, ids):
    # A signature's document owner must be checked separately if it has one.
    return {tid for tid, row in rows.items()
            if row.get('report_type') == report_type and row.get('report_id') in ids}

async def rows_for(db, name, tids=None):
    from sqlalchemy import text
    sql = f'SELECT t.ctid::text AS tid, to_jsonb(t) AS data FROM {table(name)} t'
    params = {}
    if tids is not None:
        sql += ' WHERE t.ctid::text = ANY(CAST(:ids AS text[]))'
        params['ids'] = sorted(tids)
    result = await db.execute(text(sql), params)
    return {r.tid: json_row(r.data) for r in result}

async def metadata(db):
    from sqlalchemy import text
    names = (await db.execute(text("""
        SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind IN ('r','p') ORDER BY relname
    """))).scalars().all()
    # This tool refuses partitioning/inheritance; ctid is only table-local.
    if (await db.execute(text("""
        SELECT count(*) FROM pg_inherits i
        JOIN pg_class c ON c.oid=i.inhrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'
    """))).scalar_one():
        raise RuntimeError('Unsupported inherited/partitioned tables; nothing deleted')
    fks = []
    result = await db.execute(text("""
        SELECT c.conname AS name, nc.nspname AS cs, cc.relname AS child,
               np.nspname AS ps, cp.relname AS parent, c.confdeltype AS action,
          ARRAY(SELECT a.attname FROM unnest(c.conkey) WITH ORDINALITY k(num,ord)
                JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.num ORDER BY k.ord) AS cols,
          ARRAY(SELECT a.attname FROM unnest(c.confkey) WITH ORDINALITY k(num,ord)
                JOIN pg_attribute a ON a.attrelid=c.confrelid AND a.attnum=k.num ORDER BY k.ord) AS refs
        FROM pg_constraint c
        JOIN pg_class cc ON cc.oid=c.conrelid JOIN pg_namespace nc ON nc.oid=cc.relnamespace
        JOIN pg_class cp ON cp.oid=c.confrelid JOIN pg_namespace np ON np.oid=cp.relnamespace
        WHERE c.contype='f' AND np.nspname='public' ORDER BY c.conname
    """))
    for row in result.mappings():
        item = dict(row)
        item['action'] = decode(item['action'])
        fks.append(item)
    return names, fks

async def referenced_children(db, fk, tids):
    from sqlalchemy import text
    join = ' AND '.join(f'c.{q(a)}=p.{q(b)}' for a, b in zip(fk['cols'], fk['refs']))
    sql = (f'SELECT DISTINCT c.ctid::text FROM {table(fk["child"])} c '
           f'JOIN {table(fk["parent"])} p ON {join} '
           'WHERE p.ctid::text = ANY(CAST(:ids AS text[]))')
    return set((await db.execute(text(sql), {'ids': sorted(tids)})).scalars())

async def scope(db, names, fks, expected, lock=False):
    SCHOOL, PLAN, YEAR = expected["school_id"], expected["id"], expected["academic_year"]
    from sqlalchemy import text
    row = (await db.execute(text('''
        SELECT p.id,p.school_id,p.academic_year,s.name,d.id AS district_id,d.region_id
        FROM school_plans p JOIN schools s ON s.id=p.school_id
        JOIN districts d ON d.id=s.district_id
        WHERE p.id=:id
    '''), {'id': PLAN})).mappings().one_or_none()
    if not row or row['school_id'] != SCHOOL or row['academic_year'] != YEAR:
        raise MaintenanceError('stale')
    monthly=expected.get('month_plan_id') is not None
    root_name='school_month_plans' if monthly else 'school_plans'
    root_id=expected['month_plan_id'] if monthly else PLAN
    details=dict(row)
    if monthly:
        m=(await db.execute(text('SELECT * FROM school_month_plans WHERE id=:id AND school_plan_id=:pid'),{'id':root_id,'pid':PLAN})).mappings().one_or_none()
        if not m or m['year']!=expected['calendar_year'] or m['month']!=expected['month']:raise MaintenanceError('stale')
        details['month_plan_id']=root_id
        details['monthly_plan']=dict(m)
        # A source edit between preview and confirmation invalidates the reset preview.
        annual_sources={}
        for name in ('school_plan_rows_11','school_plan_row11_responsibles','school_plan_row11_assignees','school_plan_row_11_review_places','school_plan_row_11_required_documents'):
            where='t.school_plan_id=:pid' if name=='school_plan_rows_11' else 't.row11_id IN (SELECT id FROM school_plan_rows_11 WHERE school_plan_id=:pid)'
            annual_sources[name]=[json_row(r.data) for r in await db.execute(text(f'SELECT to_jsonb(t) AS data FROM {table(name)} t WHERE '+where+' ORDER BY t.id'),{'pid':PLAN})]
        details['annual_source_stamp']=digest(annual_sources)
    root = (await db.execute(text(f'SELECT ctid::text FROM {table(root_name)} WHERE id=:id'), {'id': root_id})).scalar_one()
    selected = {root_name: {root}}
    if monthly:
        # Reviews are annual protocol records. Delete only those linked exclusively to this month.
        owned=(await db.execute(text('''SELECT r.ctid::text AS tid FROM school_task_reviews r
            WHERE r.school_plan_id=:pid
              AND EXISTS (SELECT 1 FROM school_month_plan_item_review_results x JOIN school_month_plan_items i ON i.id=x.month_item_id WHERE x.task_review_id=r.id AND i.month_plan_id=:mid)
              AND NOT EXISTS (SELECT 1 FROM school_month_plan_item_review_results x JOIN school_month_plan_items i ON i.id=x.month_item_id WHERE x.task_review_id=r.id AND i.month_plan_id<>:mid)'''),{'pid':PLAN,'mid':root_id})).scalars()
        selected['school_task_reviews']=set(owned)
    for iteration in range(60):
        changed = False
        for fk in fks:
            if fk['parent'] not in selected or fk['action'] != 'c':
                continue
            if fk['cs'] != 'public' or fk['child'] not in ALLOWED:
                raise RuntimeError('Unreviewed cascade: ' + fk['name'])
            found = await referenced_children(db, fk, selected[fk['parent']])
            old = selected.setdefault(fk['child'], set())
            if not found.issubset(old):
                old.update(found)
                changed = True
        if not changed:
            break
    else:
        raise RuntimeError('FK traversal did not converge')
    data = {name: await rows_for(db, name, ids) for name, ids in selected.items()}
    # Old signatures sometimes lack document_id and therefore have no ownership FK.
    signatures = await rows_for(db, 'report_signature_tokens')
    extra = set()
    for name, kind in [('lesson_observation_reports', 'lesson_observation'),
                       ('checking_notebooks_reports', 'checking_notebooks')]:
        ids = {v['id'] for v in data.get(name, {}).values()}
        extra |= tokens_for_reports(signatures, kind, ids)
    selected.setdefault('report_signature_tokens', set()).update(extra)
    data['report_signature_tokens'] = {k: signatures[k] for k in selected['report_signature_tokens']}
    if lock:
        for name, tids in selected.items():
            await db.execute(text(f'SELECT ctid FROM {table(name)} WHERE ctid::text=ANY(CAST(:ids AS text[])) FOR UPDATE'), {'ids': sorted(tids)})
    problems = []
    for name, records in data.items():
        for record in records.values():
            for key, expected_value in [('school_id', SCHOOL), ('school_plan_id', PLAN), ('academic_year', YEAR)]:
                if record.get(key) is not None and record[key] != expected_value:
                    problems.append(f'{name}: {key} outside reset scope')
    for fk in fks:
        if fk['parent'] not in selected:
            continue
        if fk['cs'] != 'public':
            problems.append('Cross-schema reference: ' + fk['name'])
            continue
        found = await referenced_children(db, fk, selected[fk['parent']])
        outside = found - selected.get(fk['child'], set())
        if outside:
            problems.append(f'{fk["name"]}: {len(outside)} external referencing rows')
        # A row with two owners must not silently pull an outside plan into the reset.
        if fk['child'] in data and not (monthly and fk['parent']=='school_task_reviews' and fk['child']=='school_month_plan_item_review_results'):
            parent_keys = {tuple(v.get(c) for c in fk['refs']) for v in data[fk['parent']].values()}
            for child in data[fk['child']].values():
                key = tuple(child.get(c) for c in fk['cols'])
                if all(v is not None for v in key) and key not in parent_keys:
                    problems.append('External owner on ' + fk['name'])
                    break
    if problems:
        raise MaintenanceError('cross_scope')
    if monthly:
        owned_items={v['id'] for v in data.get('school_month_plan_items',{}).values()}
        if any(v.get('month_plan_id') is not None and v['month_plan_id']!=root_id for records in data.values() for v in records.values()):raise MaintenanceError('cross_scope')
        if any(v.get('month_item_id') is not None and v['month_item_id'] not in owned_items for records in data.values() for v in records.values()):raise MaintenanceError('cross_scope')
        details['preserved_review_count']=(await db.execute(text('''SELECT count(DISTINCT r.id) FROM school_task_reviews r
            JOIN school_month_plan_item_review_results x ON x.task_review_id=r.id
            JOIN school_month_plan_items i ON i.id=x.month_item_id WHERE i.month_plan_id=:mid AND r.school_plan_id=:pid'''),{'mid':root_id,'pid':PLAN})).scalar_one()-len(data.get('school_task_reviews',{}))
    return details, selected, data


def fingerprint(root, data, fks):
    content = {n: sorted(canonical(v) for v in rows.values()) for n, rows in data.items()}
    return digest({'root': root, 'content': content, 'fks': fks})

def summary(data):
    counts = {name: len(rows) for name, rows in sorted(data.items())}
    paths = set()
    for rows in data.values():
        for row in rows.values():
            for key in FILE_FIELDS:
                v = row.get(key)
                if isinstance(v, str) and v.strip() and not v.startswith('data:'):
                    if key != 'lesson_plan_filename' or '/' in v or chr(92) in v:
                        paths.add(v.replace(chr(92), '/'))
    return {'counts': counts, 'final_documents':sum(bool(r.get('is_final')) for r in data.get('task_execution_documents',{}).values()), 'file_references': len(paths),
            'declared_bytes': sum(int(r.get('file_size') or 0) for r in data.get('task_execution_documents', {}).values())}
