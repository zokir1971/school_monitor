"""Serialize the short-code namespace, retry collisions in bulk, keep UNIQUE as last guard."""
import secrets
from sqlalchemy import select, text
from app.modules.assessment.models_diagnostic_sessions import DiagnosticParticipant as Person
from app.modules.assessment.helpers.diagnostic_credentials import code


async def allocate(db, student_ids, *, job=None, secret=None):
    from .diagnostic_session_service import digest
    # Same transaction-level lock for preparation workers, direct creation and rotation.
    await db.execute(text('SELECT pg_advisory_xact_lock(436,2)'))
    counters={sid:0 for sid in student_ids}
    pending=list(student_ids);result={};assigned=set()
    for _ in range(1000):
        if not pending:return result
        candidates={}
        for sid in pending:
            value=code(secret,job,sid,counters[sid]) if job is not None else str(secrets.randbelow(90000000)+10000000)
            candidates[sid]=(value,digest(value))
        hashes=[hashed for _,hashed in candidates.values()]
        existing=set()
        for start in range(0,len(hashes),5000):
            existing.update((await db.execute(select(Person.access_hash).where(
                Person.access_hash.in_(hashes[start:start+5000])))).scalars())
        retry=[]
        for sid,(value,hashed) in candidates.items():
            if hashed in existing or hashed in assigned:
                counters[sid]+=1;retry.append(sid)
            else:
                result[sid]=(value,counters[sid] if job is not None else None)
                assigned.add(hashed)
        pending=retry
    raise ValueError('Не удалось выделить уникальные коды. Повторите подготовку. / Бірегей кодтар берілмеді. Дайындауды қайталаңыз.')
