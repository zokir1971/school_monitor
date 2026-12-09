"""Read-only diagnostic code version audit. Never prints pupil names or codes."""
import asyncio,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

async def main():
    from sqlalchemy import select,func
    from app.db.session import async_session_maker
    from app.modules.assessment.models_diagnostic_sessions import DiagnosticSession as Session,DiagnosticParticipant as Person
    from app.modules.assessment.models_diagnostic_preparation import DiagnosticPreparation as Job
    async with async_session_maker() as db:
        rows=(await db.execute(select(Session.id,Session.created_at,Session.status,Job.spec,Job.state)
            .outerjoin(Job,Job.session_id==Session.id).order_by(Session.id.desc()).limit(10))).all()
        for row in rows:
            version=(row.spec or {}).get('credential_version',1) if row.spec is not None else None
            total,counters=(await db.execute(select(func.count(),func.count(Person.access_code_counter)).where(Person.session_id==row.id))).one()
            print(json.dumps(dict(session_id=row.id,created_at=str(row.created_at),status=row.status,
                preparation=row.state,credential_version=version,participants=total,numeric_counters=counters,
                format='8 digits' if version==2 else 'legacy letters and digits' if version==1 else 'direct creation; hashes do not reveal existing code format'),ensure_ascii=False))
        print('READ_ONLY: database unchanged; no pupil names, codes or secrets printed')

if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as exc:print('CHECK_FAILED:',type(exc).__name__);raise SystemExit(2)
