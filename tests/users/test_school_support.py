"""Offline school-support scope tests. No external DB, AI or messages."""
import unittest,time
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch
from starlette.requests import Request
from sqlalchemy import create_engine,Table,Column,Integer,MetaData,select,text
from sqlalchemy.orm import Session
from fastapi import HTTPException
import app.db.models
from app.modules.users.enums import UserRole
from app.modules.users.school_support import (
    SchoolSupportUser,new_selection,valid_selection,apply_school_support,SESSION_KEY,TTL,scoped_path,
)
from app.modules.users.permissions import assert_can_edit_school
from app.modules.users.models_school_support import school_support_audit
from app.modules.users.school_support_audit import observe_support
from app.modules.planning.services import data_maintenance_policy as maintenance


def actor(role=UserRole.SUPERUSER):
    return NS(id=1,role=role,is_active=True,school_id=None,staff_member_id=99,full_name='Root',username='root')
def school(id=94):return NS(id=id,name='Test school',district_id=1,settlement='Test')
def request(path='/planning/school/',method='GET',session=None,body=b'',headers=(),query=b''):
    async def receive():return {'type':'http.request','body':body,'more_body':False}
    scope=dict(type='http',method=method,path=path,root_path='',scheme='http',server=('test',80),headers=list(headers),query_string=query,session=session or {})
    return Request(scope,receive)


class SchoolSupportRules(unittest.IsolatedAsyncioTestCase):
    async def test_get_overrides_school_only_in_request_without_account_writes(self):
        user=actor();value=new_selection(user,94);r=request(session={SESSION_KEY:value})
        db=NS(scalar=AsyncMock(return_value=school()))
        scoped=await apply_school_support(r,db,user)
        self.assertEqual(scoped.school_id,94);self.assertEqual(scoped.role,UserRole.SUPERUSER)
        self.assertEqual(scoped.id,user.id);self.assertIsNone(user.school_id)
        self.assertIsNone(scoped.staff_member_id);self.assertEqual(user.staff_member_id,99)
        self.assertIn('_school_support_audit477',r.scope)
        self.assertEqual(r.state.school_support['school_name'],'Test school')
        with self.assertRaises(AttributeError):scoped.school_id=924

    async def test_regular_user_forged_selection_never_changes_scope(self):
        user=actor(UserRole.SCHOOL_ADMIN);user.school_id=403
        r=request(session={SESSION_KEY:new_selection(actor(),94)})
        db=NS(scalar=AsyncMock())
        self.assertIs(await apply_school_support(r,db,user),user)
        self.assertEqual(user.school_id,403);db.scalar.assert_not_awaited()
        self.assertNotIn(SESSION_KEY,r.session)

    async def test_selection_is_actor_bound_and_expires(self):
        user=actor();value=new_selection(user,94)
        self.assertTrue(valid_selection(value,user,now=value['issued_at']+TTL))
        self.assertFalse(valid_selection(value,user,now=value['issued_at']+TTL+1))
        self.assertFalse(valid_selection(value,NS(id=2)))
        self.assertFalse(valid_selection(value,user,now=value['issued_at']-1))
        for changed in [dict(value,school_id='94'),dict(value,school_id=-1),dict(value,token='')]:
            self.assertFalse(valid_selection(changed,user))

    async def test_school_page_requires_selection_but_global_super_functions_do_not(self):
        user=actor();db=NS(scalar=AsyncMock())
        with self.assertRaises(HTTPException)as cm:await apply_school_support(request(),db,user)
        self.assertEqual(cm.exception.status_code,303)
        self.assertIs(await apply_school_support(request('/planning/super/directions'),db,user),user)
        self.assertIs(await apply_school_support(request('/planning/data/preview','POST'),db,user),user)

    async def test_missing_school_expires_selection(self):
        user=actor();r=request(session={SESSION_KEY:new_selection(user,94)})
        with self.assertRaises(HTTPException):await apply_school_support(r,NS(scalar=AsyncMock(return_value=None)),user)
        self.assertNotIn(SESSION_KEY,r.session)

    async def test_post_requires_current_context_token(self):
        user=actor();value=new_selection(user,94);db=NS(scalar=AsyncMock(return_value=school()))
        for token in [None,'wrong',new_selection(user,94)['token']]:
            r=request(method='POST',session={SESSION_KEY:value},headers=[] if token is None else [(b'x-school-support-token',token.encode())])
            with self.assertRaises(HTTPException)as cm:await apply_school_support(r,db,user)
            self.assertEqual(cm.exception.status_code,409)
            self.assertNotIn('_school_support_audit477',r.scope)
        r=request(method='POST',session={SESSION_KEY:value},headers=[(b'x-school-support-token',value['token'].encode())])
        self.assertEqual((await apply_school_support(r,db,user)).school_id,94)

    async def test_form_token_preserves_business_fields_and_files_metadata(self):
        from urllib.parse import urlencode
        user=actor();value=new_selection(user,94)
        r=request(method='POST',session={SESSION_KEY:value},body=urlencode(dict(school_support_token=value['token'],topic='Test')).encode(),headers=[(b'content-type',b'application/x-www-form-urlencoded')])
        await apply_school_support(r,NS(scalar=AsyncMock(return_value=school())),user)
        form=await r.form();self.assertEqual(form.get('topic'),'Test');self.assertNotIn('school_support_token',form)

    async def test_old_school_form_or_foreign_origin_cannot_save(self):
        user=actor();value=new_selection(user,94);db=NS(scalar=AsyncMock(return_value=school()))
        for query,origin in [(b'school_id=924',None),(b'','https://other.test')]:
            headers=[(b'x-school-support-token',value['token'].encode())]
            if origin:headers.append((b'origin',origin.encode()))
            r=request(method='POST',session={SESSION_KEY:value},query=query,headers=headers)
            with self.assertRaises(HTTPException):await apply_school_support(r,db,user)

    async def test_scoped_permission_cannot_edit_another_school(self):
        user=SchoolSupportUser(actor(),school())
        assert_can_edit_school(user,school_id=94)
        with self.assertRaises(HTTPException):assert_can_edit_school(user,school_id=924)
        assert_can_edit_school(actor(),school_id=924)

    async def test_global_actor_unchanged_while_banner_retains_selected_school(self):
        user=actor();r=request('/dashboards/l0',session={SESSION_KEY:new_selection(user,94)})
        actual=await apply_school_support(r,NS(scalar=AsyncMock(return_value=school())),user)
        self.assertIs(actual,user);self.assertIsNone(actual.school_id)
        self.assertEqual(r.state.school_support['school_id'],94)

    async def test_primary_admin_rule_preserved_and_super_requires_explicit_school(self):
        with patch.object(maintenance,'actor',AsyncMock(return_value=dict(id=1,role='superuser',school_id=None,is_active=True))):
            with self.assertRaises(maintenance.MaintenanceError):await maintenance.authorize(NS(),1,'school_reset')
            scoped=await maintenance.authorize(NS(),1,'school_reset',94)
            self.assertEqual(scoped['school_id'],94)
        with patch.object(maintenance,'actor',AsyncMock(return_value=dict(id=2,role='school_admin',school_id=403,is_active=True))),patch.object(maintenance,'primary_admin_id',AsyncMock(return_value=2)):
            with self.assertRaises(maintenance.MaintenanceError):await maintenance.authorize(NS(),2,'school_reset',94)

    async def test_assessment_scope_options_are_limited_to_selected_school(self):
        from app.modules.assessment.repositories.work_plan_repo import scope_options
        captured=[]
        class Result:
            def all(self):return [NS(id=94,name='Test school')]
        class DB:
            async def execute(self,statement):captured.append(str(statement));return Result()
        options=await scope_options(DB(),SchoolSupportUser(actor(),school()))
        self.assertEqual([o['value'] for o in options],['school:94'])
        self.assertEqual(len(captured),1);self.assertIn('schools.id =',captured[0])

    def test_school_route_inventory(self):
        for path in ['/planning/school/plan/1','/staff/school/members','/education/class-subjects','/school-admin/method-associations','/staff/tasks/review','/staff/reviews','/staff/assessment','/assessment/diagnostics','/statistics/execution','/monitoring/staff-rating']:
            self.assertTrue(scoped_path(path),path)
        self.assertFalse(scoped_path('/planning/super/directions'))
        self.assertFalse(scoped_path('/access-recovery/change-password'))


class TransactionAuditRules(unittest.TestCase):
    def test_proxy_orm_refresh_and_commit_leave_account_scope_unchanged(self):
        from app.modules.users.models import User
        engine=create_engine('sqlite://')
        User.__table__.create(engine)
        with Session(engine,expire_on_commit=False) as db:
            actual=User(id=1,username='root',iin='000000000000',full_name='Root',password_hash='test',role=UserRole.SUPERUSER,is_active=True)
            db.add(actual);db.commit()
            scoped=SchoolSupportUser(actual,school())
            self.assertIsNone(actual.school_id);self.assertNotIn(actual,db.dirty)
            db.rollback()
            self.assertEqual(scoped.id,1);self.assertEqual(scoped.role,UserRole.SUPERUSER)
            db.refresh(scoped)
            self.assertEqual(scoped.school_id,94);self.assertEqual(scoped.id,1)
            db.commit()
        with Session(engine) as db:
            actual=db.get(User,1)
            self.assertIsNone(actual.school_id);self.assertEqual(actual.role,UserRole.SUPERUSER)
        engine.dispose()

    def test_atomic_audit_writes_rollbacks_noops_select_and_savepoints(self):
        engine=create_engine('sqlite://')
        meta=MetaData();business=Table('support_test_business',meta,Column('id',Integer,primary_key=True),Column('value',Integer))
        meta.create_all(engine);school_support_audit.create(engine)
        ctx={'_school_support_audit477':dict(actor_user_id=1,school_id=94,context_id='x'*32,method='POST',path='/planning/school/create')}
        def count():
            with engine.connect()as connection:return len(connection.execute(select(school_support_audit)).all())
        with Session(engine)as db:
            cleanup=observe_support(db,ctx)
            db.execute(business.insert().values(id=1,value=1));db.commit();self.assertEqual(count(),1)
            db.execute(business.update().values(value=2));db.rollback();self.assertEqual(count(),1)
            db.execute(text('UPDATE support_test_business SET value=3 WHERE id=1'));db.commit();self.assertEqual(count(),2)
            db.execute(text('UPDATE support_test_business SET value=9 WHERE id=999'));db.commit();self.assertEqual(count(),2)
            db.execute(text("SELECT 'UPDATE' AS label FROM support_test_business"));db.commit();self.assertEqual(count(),2)
            with db.begin_nested():db.execute(business.update().values(value=4))
            db.commit();self.assertEqual(count(),3)
            nested=db.begin_nested();db.execute(business.update().values(value=5));nested.rollback();db.commit();self.assertEqual(count(),3)
            cleanup();db.execute(business.update().values(value=6));db.commit();self.assertEqual(count(),3)
        engine.dispose()

if __name__=='__main__':unittest.main()
