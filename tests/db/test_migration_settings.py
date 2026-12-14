"""Test the real Alembic env with isolated settings and an in-memory DB.

PostgreSQL connection selection is asserted before SQLAlchemy is redirected
into SQLite. Only PostgreSQL's session bootstrap is adapted by the test.
No configured application database or external service is contacted.
"""
from __future__ import annotations
import importlib.util
import io
import os
import sys
import tempfile
import types
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import sqlalchemy as sa
from sqlalchemy.engine import URL
from sqlalchemy.pool import StaticPool, NullPool
from alembic import command
from alembic.config import Config

PROJECT = Path(__file__).resolve().parents[2]
ENV_SOURCE = PROJECT / 'app/db/migrations/env.py'
MIGRATION_SOURCE = PROJECT / 'app/db/migrations/versions/f71b104ac671_school_support_audit.py'


class MigrationSettings(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='sm-migration-test-')
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        scripts = self.root/'migrations'
        (scripts/'versions').mkdir(parents=True)
        (scripts/'env.py').write_bytes(ENV_SOURCE.read_bytes())
        (scripts/'versions/f71.py').write_bytes(MIGRATION_SOURCE.read_bytes())
        (scripts/'versions/f70.py').write_text("revision='f70b104ac670'\ndown_revision=None\ndef upgrade(): pass\ndef downgrade(): pass\n")
        self.output = io.StringIO()
        self.cfg = Config(stdout=self.output)
        self.cfg.set_main_option('script_location', str(scripts))
        # Deliberately wrong old INI option: the tested env must ignore it.
        self.cfg.set_main_option('sqlalchemy.url', 'postgresql+psycopg2://old:OLD_INI_SECRET@wrong-host/wrong_db')
        self.password = 'CURRENT_SECRET_%@:/# ?кириллица'
        self.url = URL.create('postgresql+asyncpg',username='app_user',password=self.password,
                              host='localhost',port=5432,database='school_monitor')
        self.calls = []
        self.engine = sa.create_engine('sqlite://',poolclass=StaticPool)
        self.addCleanup(self.engine.dispose)
        with self.engine.begin() as db:
            db.exec_driver_sql("ATTACH DATABASE ':memory:' AS public")
            db.exec_driver_sql('CREATE TABLE public.alembic_version (version_num VARCHAR(32) PRIMARY KEY)')
            db.exec_driver_sql("INSERT INTO public.alembic_version VALUES ('f70b104ac670')")
            db.exec_driver_sql('CREATE TABLE users (id INTEGER PRIMARY KEY)')
            db.exec_driver_sql('CREATE TABLE schools (id INTEGER PRIMARY KEY)')
            db.exec_driver_sql('INSERT INTO users VALUES (1)')
            db.exec_driver_sql('INSERT INTO schools VALUES (403)')
        original_isolation = self.engine.dialect._assert_and_set_isolation_level
        self.engine.dialect._assert_and_set_isolation_level = lambda conn, level: original_isolation(
            conn, 'SERIALIZABLE' if level == 'READ COMMITTED' else level)
        @sa.event.listens_for(self.engine, 'before_cursor_execute', retval=True)
        def adapt_session_bootstrap(_conn,_cursor,statement,parameters,_context,_many):
            if statement == 'SET search_path TO public':
                return 'SELECT 1', parameters
            return statement, parameters

    @contextmanager
    def app(self, value=None, settings_error=None, allow_connect=True):
        modules = {n:types.ModuleType(n)for n in ('app','app.core','app.core.config','app.db','app.db.base','app.db.models')}
        for n in ('app','app.core','app.db'): modules[n].__path__ = []
        modules['app'].core=modules['app.core'];modules['app'].db=modules['app.db']
        modules['app.core'].config=modules['app.core.config']
        modules['app.db'].base=modules['app.db.base'];modules['app.db'].models=modules['app.db.models']
        modules['app.db.base'].Base=types.SimpleNamespace(metadata=sa.MetaData())
        def get_settings():
            if settings_error:raise settings_error
            return types.SimpleNamespace(DATABASE_URL=value or self.url.render_as_string(hide_password=False))
        modules['app.core.config'].get_settings=get_settings
        def connect(url,**kw):
            self.assertTrue(allow_connect,'Offline SQL unexpectedly opened a connection')
            self.assertIsInstance(url,URL)
            self.assertEqual(url.password,self.password)
            self.assertEqual(url.drivername,'postgresql+psycopg2')
            self.assertEqual(url.host,'localhost')
            self.assertEqual(url.database,'school_monitor')
            self.assertIs(kw['poolclass'],NullPool)
            self.assertTrue(kw['hide_parameters']);self.assertFalse(kw['echo'])
            self.calls.append(url)
            return self.engine
        with patch.dict(sys.modules,modules), patch('sqlalchemy.create_engine',side_effect=connect):
            yield

    def test_normal_current_ignores_outdated_ini_and_is_readonly(self):
        before=self.cfg.get_main_option('sqlalchemy.url')
        with self.app():command.current(self.cfg)
        self.assertIn('f70b104ac670',self.output.getvalue())
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.cfg.get_main_option('sqlalchemy.url'),before)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(sa.text('SELECT version_num FROM public.alembic_version')).scalar_one(),'f70b104ac670')
            self.assertIsNone(db.execute(sa.text("SELECT name FROM sqlite_master WHERE name='school_support_audit'")).scalar_one_or_none())

    def test_real_f71_upgrade_and_repeat_current(self):
        with self.app():
            command.upgrade(self.cfg,'f71b104ac671')
            command.current(self.cfg)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(sa.text('SELECT version_num FROM public.alembic_version')).scalar_one(),'f71b104ac671')
            self.assertEqual(db.execute(sa.text('SELECT count(*) FROM school_support_audit')).scalar_one(),0)
            self.assertEqual(db.execute(sa.text('SELECT count(*) FROM users')).scalar_one(),1)
            self.assertEqual(db.execute(sa.text('SELECT count(*) FROM schools')).scalar_one(),1)
            indexes=set(db.execute(sa.text("SELECT name FROM sqlite_master WHERE type='index'")).scalars())
            self.assertTrue({'ix_school_support_audit_school_created','ix_school_support_audit_actor_created'}<=indexes)
        self.assertIn('f71b104ac671',self.output.getvalue())

    def test_offline_sql_without_connection_or_secret(self):
        output=io.StringIO();self.cfg.output_buffer=output
        with self.app(allow_connect=False),redirect_stdout(output),redirect_stderr(output):
            command.upgrade(self.cfg,'f70b104ac670:f71b104ac671',sql=True)
        sql=output.getvalue()
        self.assertIn('CREATE TABLE school_support_audit',sql)
        self.assertIn('ix_school_support_audit_school_created',sql)
        self.assertNotIn('CURRENT_SECRET',sql);self.assertNotIn('OLD_INI_SECRET',sql)
        self.assertEqual(self.calls,[])

    def test_special_password_characters_survive_online_url(self):
        for password in ('percent%value','@:/?#[]',"single' double\" slash\\",'кириллица'):
            with self.subTest(password_case=len(password)):
                self.password=password
                self.url=self.url.set(password=password)
                with self.app():command.current(self.cfg)

    def test_missing_settings_never_fall_back_or_disclose_secret(self):
        with self.app(settings_error=ValueError('PRIVATE_SETTINGS_SECRET')):
            with self.assertRaisesRegex(RuntimeError,'Unable to load application DATABASE_URL') as result:
                command.current(self.cfg)
        self.assertTrue(result.exception.__suppress_context__)
        self.assertNotIn('PRIVATE_SETTINGS_SECRET',str(result.exception))
        self.assertEqual(self.calls,[])

    def test_malformed_url_fails_without_ini_fallback(self):
        with self.app(value='not-a-url-PRIVATE_SECRET'):
            with self.assertRaisesRegex(RuntimeError,'Unable to load application DATABASE_URL'):
                command.current(self.cfg)
        self.assertEqual(self.calls,[])

    def test_other_database_backend_is_rejected(self):
        with self.app(value='sqlite:///unexpected.db'):
            with self.assertRaisesRegex(RuntimeError,'PostgreSQL DATABASE_URL'):
                command.current(self.cfg)
        self.assertEqual(self.calls,[])

    def test_current_does_not_require_sqlalchemy_url_in_ini(self):
        self.cfg.remove_main_option('sqlalchemy.url')
        with self.app():command.current(self.cfg)
        self.assertIn('f70b104ac670',self.output.getvalue())


class ApplicationSettingsPrecedence(unittest.TestCase):
    def test_environment_overrides_dotenv_and_dotenv_still_works(self):
        path=PROJECT/'app/core/config.py'
        name='isolated_migration_application_config'
        spec=importlib.util.spec_from_file_location(name,path)
        module=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{name:module}):spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix='sm-settings-test-') as folder:
            root=Path(folder);dotenv=root/'.env'
            file_url='postgresql+asyncpg://file_user:file_password@localhost/file_db'
            process_url='postgresql+asyncpg://env_user:env_password@localhost/process_db'
            dotenv.write_text(f"DATABASE_URL='{file_url}'\nSECRET_KEY=test-key\nCODE_PEPPER=test-pepper\n")
            with patch.dict(os.environ,{},clear=True):
                settings=module.Settings(_env_file=dotenv)
                self.assertEqual(settings.DATABASE_URL,file_url)
                with patch.dict(os.environ,{'DATABASE_URL':process_url}):
                    settings=module.Settings(_env_file=dotenv)
                    self.assertEqual(settings.DATABASE_URL,process_url)


if __name__=='__main__':unittest.main()
