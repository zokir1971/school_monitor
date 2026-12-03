"""Full school admin delegation. Caller commits; every mutation locks the school first."""
import hashlib,json
from sqlalchemy import select,func,update
from app.modules.users.models import User
from app.modules.users.enums import UserRole
from app.modules.users.models_school_admin_access import SchoolAdminAccessEvent as Event
from app.modules.staff.models_staff_school import SchoolStaffMember as Staff
from app.modules.org.models import School
from app.modules.org.governance import school_authority_clause
LIMIT=3
ROLES={'school_admin','school_staff','teacher'}

def role(v):return getattr(v,'value',v)
class AccessError(ValueError):pass

def fingerprint(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,default=str,ensure_ascii=False).encode()).hexdigest()

async def scope(db,uid,sid,lock=False):
    # Matches registration-code order: school, then account/code. No authority derived from form fields.
    S,U=School.__table__,User.__table__
    if lock:await db.execute(select(S.c.id).where(S.c.id==sid).with_for_update())
    actor=(await db.execute(select(U).where(U.c.id==uid))).mappings().first()
    if not actor or not actor['is_active']:raise AccessError('forbidden')
    r=role(actor['role'])
    if r=='school_admin':clause=S.c.id==actor['school_id']
    elif r=='superuser':clause=S.c.id==sid
    elif r in {'region_admin','district_admin'}:clause=school_authority_clause(actor)
    else:raise AccessError('forbidden')
    school=(await db.execute(select(S.c.id,S.c.name).where(S.c.id==sid,clause))).mappings().first()
    if not school:raise AccessError('forbidden')
    return actor,school

async def count(db,sid):
    return await db.scalar(select(func.count()).select_from(User).where(User.school_id==sid,User.role==UserRole.SCHOOL_ADMIN,User.is_active.is_(True)))

async def state(db,uid,sid):
    actor,school=await scope(db,uid,sid)
    U,M,E=User.__table__,Staff.__table__,Event.__table__
    users=list((await db.execute(select(U.c.id,U.c.school_id,U.c.staff_member_id,U.c.role,U.c.is_active,U.c.full_name).where(U.c.school_id==sid).order_by(U.c.id))).mappings())
    members=list((await db.execute(select(M.c.id,M.c.is_active).where(M.c.school_id==sid).order_by(M.c.id))).mappings())
    bymember={m['id']:m for m in members}
    events=list((await db.execute(select(E).where(E.c.school_id==sid).order_by(E.c.id.desc()))).mappings())
    latest={}
    for e in events:latest.setdefault(e['target_user_id'],e)
    admins=[dict(u) for u in users if role(u['role'])=='school_admin' and u['is_active']]
    candidates=[]
    for u in users:
        m=bymember.get(u['staff_member_id']);r=role(u['role'])
        if u['is_active'] and m and m['is_active'] and r in ROLES:
            e=latest.get(u['id']);return_role=e['previous_role'] if e and e['action']=='grant' else None
            candidates.append(dict(u,role=r,return_role=return_role))
    stamp=fingerprint(dict(school=sid,actor=dict(actor),users=[dict(u)for u in users],members=[dict(m)for m in members],events=[dict(e)for e in events]))
    # Never return password hashes or IINs to the template.
    return dict(accounts={u['staff_member_id']:dict(id=u['id'],role=role(u['role']),active=u['is_active'])for u in users if u['staff_member_id'] is not None},school=dict(school),admins=admins,candidates=candidates,events=[dict(e)for e in events[:100]],stamp=stamp,limit=LIMIT,actor_role=role(actor['role']))

async def change(db,uid,sid,target_id,action,stamp,return_role=None):
    actor,_=await scope(db,uid,sid,lock=True)
    if action not in {'grant','revoke'}:raise AccessError('invalid')
    current=await state(db,uid,sid)
    if stamp!=current['stamp']:raise AccessError('stale')
    target=next((u for u in current['candidates'] if u['id']==target_id),None)
    if not target:raise AccessError('account')
    before=target['role'];after='school_admin'
    if action=='grant':
        if before=='school_admin':raise AccessError('stale')
        if len(current['admins'])>=LIMIT:raise AccessError('limit')
    else:
        if before!='school_admin':raise AccessError('invalid')
        if len(current['admins'])<=1:raise AccessError('last')
        after=target['return_role']
        if after not in {'school_staff','teacher'}:
            # Old accounts have no recorded original role. Only a territorial/super admin may explicitly select it.
            if role(actor['role'])=='school_admin' or return_role not in {'school_staff','teacher'}:raise AccessError('legacy')
            after=return_role
    await db.execute(update(User.__table__).where(User.id==target_id,User.school_id==sid,User.is_active.is_(True)).values(role=UserRole(after)))
    db.add(Event(school_id=sid,target_user_id=target_id,actor_user_id=uid,action=action,previous_role=before,next_role=after))
    await db.flush()
    return after
