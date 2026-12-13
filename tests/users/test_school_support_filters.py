"""Territory filters: isolated SQLite lookups and pure URL/input regressions."""
import unittest
from types import SimpleNamespace as NS
from urllib.parse import urlsplit,parse_qs
from fastapi import HTTPException
from sqlalchemy import create_engine,event
from sqlalchemy.orm import Session
from app.routers.web.super_school_access_web import filter_id,filter_options,page_url

class FilterParameters(unittest.TestCase):
    def test_all_and_selected_ids(self):
        for value in ['',None,'  ']:self.assertIsNone(filter_id(value))
        self.assertEqual(filter_id('94'),94);self.assertEqual(filter_id(' 094 '),94)
    def test_bad_ids_rejected(self):
        for value in ['abc','0','-1','2147483648','1 OR 1=1','１','9'*5000]:
            with self.subTest(value=value),self.assertRaises(HTTPException):filter_id(value)
    def test_pagination_keeps_every_filter_and_encoded_search(self):
        url=page_url(q='Дарын & №94',drafts=True,region_id=1,district_id=10,school_id=94,page=3)
        self.assertEqual(parse_qs(urlsplit(url).query),dict(q=['Дарын & №94'],drafts=['true'],region_id=['1'],district_id=['10'],school_id=['94'],page=['3']))
    def test_all_filters_are_omitted_from_page_url(self):
        url=page_url(q='',drafts=False,region_id=None,district_id=None,school_id=None,page=2)
        self.assertEqual(parse_qs(urlsplit(url).query),{'page':['2']})

class TerritoryLookups(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine=create_engine('sqlite://')
        with self.engine.begin()as db:
            db.exec_driver_sql('CREATE TABLE regions(id INTEGER PRIMARY KEY,name TEXT)')
            db.exec_driver_sql('CREATE TABLE districts(id INTEGER PRIMARY KEY,name TEXT,region_id INTEGER)')
            db.exec_driver_sql('CREATE TABLE schools(id INTEGER PRIMARY KEY,name TEXT,district_id INTEGER)')
            db.exec_driver_sql("INSERT INTO regions VALUES(1,'Region A'),(2,'Region B')")
            db.exec_driver_sql("INSERT INTO districts VALUES(10,'District A',1),(11,'District B',1),(20,'District C',2)")
            db.exec_driver_sql("INSERT INTO schools VALUES(94,'Alpha school',10),(350,'Second school',10),(924,'Beta school',11),(999,'Other region school',20)")
        self.sql=[]
        event.listen(self.engine,'before_cursor_execute',lambda conn,cursor,statement,*args:self.sql.append(statement))
        self.db=Session(self.engine)
        class AsyncBoundary:
            async def execute(inner,statement):return self.db.execute(statement)
        self.reader=AsyncBoundary()
    def tearDown(self):
        self.db.close();self.engine.dispose()
        self.assertTrue(all(q.lstrip().upper().startswith('SELECT')for q in self.sql),self.sql)
    async def test_initial_lists_do_not_load_all_schools(self):
        data=await filter_options(self.reader,None,None,None)
        self.assertEqual({r['id']for r in data['regions']},{1,2})
        self.assertEqual({r['id']for r in data['districts']},{10,11,20})
        self.assertEqual(data['filter_schools'],[]);self.assertFalse(data['filters_reset'])
        self.assertEqual(len(self.sql),2)
    async def test_region_limits_districts(self):
        data=await filter_options(self.reader,1,None,None)
        self.assertEqual({r['id']for r in data['districts']},{10,11})
    async def test_district_limits_schools_and_keeps_selection(self):
        data=await filter_options(self.reader,1,10,94)
        self.assertEqual({r['id']for r in data['filter_schools']},{94,350})
        self.assertEqual(data['school_id'],94);self.assertFalse(data['filters_reset'])
    async def test_district_can_be_used_with_all_regions(self):
        data=await filter_options(self.reader,None,20,999)
        self.assertEqual(data['school_id'],999);self.assertIsNone(data['region_id'])
    async def test_old_district_and_school_cleared_on_region_change(self):
        data=await filter_options(self.reader,1,20,999)
        self.assertIsNone(data['district_id']);self.assertIsNone(data['school_id']);self.assertTrue(data['filters_reset'])
    async def test_old_school_cleared_on_district_change(self):
        data=await filter_options(self.reader,1,10,924)
        self.assertIsNone(data['school_id']);self.assertEqual(data['district_id'],10);self.assertTrue(data['filters_reset'])
    async def test_school_without_district_cleared(self):
        data=await filter_options(self.reader,1,None,94)
        self.assertIsNone(data['school_id']);self.assertTrue(data['filters_reset'])
    async def test_missing_region_is_reported(self):
        with self.assertRaises(HTTPException)as error:await filter_options(self.reader,999,None,None)
        self.assertEqual(error.exception.status_code,400)

if __name__=='__main__':unittest.main()
