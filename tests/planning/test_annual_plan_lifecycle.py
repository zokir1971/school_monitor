"""Offline lifecycle regressions: no database connections or AI requests."""
import unittest
from datetime import date
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from fastapi import HTTPException
import app.db.models  # register mappings before constructing copied rows
from app.modules.planning.enums import PlanStatus
from app.modules.planning.utils.academic_year import current_academic_year, AcademicYearError
from app.modules.planning.utils.annual_plan_policy import (
    AnnualPlanPolicyError, creation_state, require_activation, require_current_year,
    require_month_calendar,
)
from app.modules.planning.services.school_plan_service import SchoolPlanningService as Service
from app.modules.planning.repositories.school_plan_repository import SchoolPlanningRepo as Repo
from app.modules.planning.services.archive_service import PlanningArchiveService as Archive

CURRENT = '2026-2027'
def plan(id=1, year=CURRENT, status='draft', school_id=350):
    return NS(id=id, academic_year=year, status=status, school_id=school_id, template_id=1)


class CalendarRules(unittest.TestCase):
    def test_cycle_boundaries(self):
        cases = [(date(2026,7,31),'2025-2026'),(date(2026,8,1),CURRENT),
                 (date(2026,12,31),CURRENT),(date(2027,1,1),CURRENT),
                 (date(2027,7,31),CURRENT),(date(2027,8,1),'2027-2028')]
        for today, expected in cases:
            with self.subTest(today=today):self.assertEqual(current_academic_year(today), expected)

    def test_only_current_year_is_creatable(self):
        self.assertEqual(require_current_year(None,current=CURRENT), CURRENT)
        self.assertEqual(require_current_year('2026–2027',current=CURRENT),CURRENT)
        for year in ['2025-2026','2027-2028','2026-2028','bad','']:
            with self.subTest(year=year), self.assertRaises((AnnualPlanPolicyError,AcademicYearError)):
                require_current_year(year,current=CURRENT)

    def test_historical_archives_do_not_block_current_creation(self):
        self.assertEqual(creation_state([plan(year='2025-2026',status='archived')],CURRENT).kind,'new')

    def test_any_active_year_blocks_creation_even_with_current_draft(self):
        for year in ['2025-2026',CURRENT,'2027-2028']:
            self.assertEqual(creation_state([plan(year=year,status=PlanStatus.ACTIVE),plan(2)],CURRENT).kind,'active')

    def test_draft_and_archived_current_year_are_reused_or_blocked(self):
        self.assertEqual(creation_state([plan()],CURRENT).kind,'draft')
        self.assertEqual(creation_state([plan(status='archived')],CURRENT).kind,'existing')

    def test_multiple_active_plans_block_every_write(self):
        plans=[plan(status='active'),plan(2,year='2025-2026',status='active')]
        self.assertEqual(creation_state(plans,CURRENT).kind,'conflict')
        with self.assertRaises(AnnualPlanPolicyError):require_activation(plans[0],plans,CURRENT)

    def test_archived_and_noncurrent_plans_cannot_activate(self):
        for item in [plan(status='archived'),plan(year='2025-2026'),plan(year='2027-2028')]:
            with self.subTest(item=item),self.assertRaises(AnnualPlanPolicyError):
                require_activation(item,[item],CURRENT)

    def test_month_calendar_includes_august_start_and_june_end(self):
        require_month_calendar([NS(month=8,year=2026),NS(month=6,year=2027)],CURRENT)
        for month,year in [(8,2027),(9,2025),(3,2026),(4,2026),(7,2027)]:
            with self.subTest(month=month,year=year),self.assertRaises(AnnualPlanPolicyError):
                require_month_calendar([NS(month=month,year=year)],CURRENT)

    def test_finished_year_archival_rule_is_preserved(self):
        with self.assertRaises(HTTPException):Archive._validate_academic_year_is_finished(CURRENT,today=date(2027,6,30))
        Archive._validate_academic_year_is_finished(CURRENT,today=date(2027,7,1))

    def test_messages_in_russian_and_kazakh(self):
        for code in ['year','active','existing','state','calendar','conflict']:
            error=AnnualPlanPolicyError(code,current=CURRENT,year='2025-2026')
            self.assertNotEqual(error.localized('ru'),error.localized('kk'))


class ServiceRules(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db=NS(commit=AsyncMock(),rollback=AsyncMock())
        self.patches=[]
        for name,value in dict(lock_school_plans=[],get_template=NS(is_active=True),
            list_template_directions=[],list_template_rows4_by_td_ids=[],list_template_rows11_by_td_ids=[],
            create_school_plan=plan(100),bulk_add_school_rows4=None,bulk_add_school_rows11=None,
            lock_plan_months=[],mark_plan_active=True).items():
            mock=AsyncMock(return_value=value);p=patch.object(Repo,name,mock);p.start();self.patches.append(p)
        self.clock=patch('app.modules.planning.services.school_plan_service.current_academic_year',return_value=CURRENT)
        self.clock.start()

    def tearDown(self):
        self.clock.stop()
        for p in reversed(self.patches):p.stop()

    async def create(self,year=CURRENT,**kw):
        return await Service.create_plan_from_template(self.db,school_id=350,template_id=1,academic_year=year,**kw)

    async def activate(self,id=1):
        return await Service.activate_plan(self.db,school_id=350,plan_id=id)

    async def test_creation_uses_current_year_without_activation(self):
        result=await self.create(None)
        self.assertEqual(result.plan_id,100)
        self.assertEqual(Repo.create_school_plan.call_args.kwargs['academic_year'],CURRENT)
        Repo.mark_plan_active.assert_not_awaited()
        self.db.commit.assert_awaited_once()

    async def test_current_draft_resumed_without_template_copy_or_activation(self):
        Repo.lock_school_plans.return_value=[plan(45)]
        result=await self.create()
        self.assertEqual(result.plan_id,45)
        Repo.get_template.assert_not_awaited()
        Repo.create_school_plan.assert_not_awaited()
        Repo.mark_plan_active.assert_not_awaited()

    async def test_active_plan_blocks_creation_and_compatibility_bypass(self):
        for year in ['2025-2026',CURRENT]:
            Repo.lock_school_plans.return_value=[plan(year=year,status='active')]
            with self.assertRaises(AnnualPlanPolicyError):await self.create(allow_multiple_per_year=True)
        Repo.create_school_plan.assert_not_awaited()
        self.db.commit.assert_not_awaited()
        self.assertEqual(self.db.rollback.await_count,2)

    async def test_old_future_and_malformed_years_leave_state_unchanged(self):
        for year in ['2025-2026','2027-2028','2026-2028','']:
            with self.assertRaises((AnnualPlanPolicyError,AcademicYearError)):await self.create(year)
        Repo.create_school_plan.assert_not_awaited()
        Repo.mark_plan_active.assert_not_awaited()
        self.assertEqual(self.db.rollback.await_count,4)

    async def test_other_active_never_archived_by_activation(self):
        old=plan(2,year='2025-2026',status='active')
        Repo.lock_school_plans.return_value=[plan(),old]
        with self.assertRaises(AnnualPlanPolicyError):await self.activate()
        self.assertEqual(old.status,'active')
        Repo.mark_plan_active.assert_not_awaited()
        self.db.rollback.assert_awaited_once()

    async def test_current_draft_activates_only_target(self):
        Repo.lock_school_plans.return_value=[plan(),plan(2,year='2025-2026',status='archived')]
        await self.activate()
        Repo.mark_plan_active.assert_awaited_once_with(self.db,plan_id=1,school_id=350,academic_year=CURRENT)
        self.db.commit.assert_awaited_once()

    async def test_repeat_activation_is_idempotent(self):
        Repo.lock_school_plans.return_value=[plan(status='active')]
        await self.activate()
        Repo.mark_plan_active.assert_not_awaited()
        self.db.commit.assert_awaited_once()

    async def test_foreign_or_missing_plan_cannot_activate(self):
        Repo.lock_school_plans.return_value=[]
        with self.assertRaises(HTTPException) as cm:await self.activate(999)
        self.assertEqual(cm.exception.status_code,404)
        Repo.mark_plan_active.assert_not_awaited()

    async def test_calendar_error_blocks_activation(self):
        Repo.lock_school_plans.return_value=[plan()]
        Repo.lock_plan_months.return_value=[NS(month=8,year=2027)]
        with self.assertRaises(AnnualPlanPolicyError) as cm:await self.activate()
        self.assertEqual(cm.exception.code,'calendar')
        Repo.mark_plan_active.assert_not_awaited()
        self.db.rollback.assert_awaited_once()

    async def test_copy_failure_rolls_back_whole_creation(self):
        Repo.bulk_add_school_rows11.side_effect=RuntimeError('test copy failure')
        with self.assertRaises(RuntimeError):await self.create()
        self.db.commit.assert_not_awaited()
        self.db.rollback.assert_awaited_once()

    async def test_template_rows_and_localizations_are_copied(self):
        Repo.list_template_directions.return_value=[NS(id=20,direction_id=1)]
        r4=NS(template_direction_id=20,row_order=1,no='1',control_object='object',risk_text='risk',decision_text='decision',text_i18n={'ru':{'control_object':'объект'}})
        r11=NS(template_direction_id=20,row_order=1,topic='topic',goal='goal',control_object='object',control_type=None,methods=None,deadlines=None,responsibles=None,review_place=None,management_decision=None,second_control=None,period_type='monthly',period_value_int=None,period_values=None,text_i18n={'ru':{'topic':'тема'}})
        Repo.list_template_rows4_by_td_ids.return_value=[r4]
        Repo.list_template_rows11_by_td_ids.return_value=[r11]
        await self.create()
        copy4=Repo.bulk_add_school_rows4.call_args.args[1][0]
        copy11=Repo.bulk_add_school_rows11.call_args.args[1][0]
        self.assertEqual(copy4.text_i18n,r4.text_i18n)
        self.assertEqual(copy11.text_i18n,r11.text_i18n)
        self.assertIsNot(copy11.text_i18n,r11.text_i18n)
        self.assertEqual(copy11.period_type,'monthly')
        self.assertEqual(copy11.school_plan_id,100)



class ConcurrentServiceRules(unittest.IsolatedAsyncioTestCase):
    async def test_double_create_under_parent_lock_returns_one_draft(self):
        import asyncio
        gate=asyncio.Lock();plans=[]
        class DB:
            held=False
            async def commit(self):self.held=False;gate.release()
            async def rollback(self):
                if self.held:self.held=False;gate.release()
        async def lock(db,*,school_id):
            await gate.acquire();db.held=True;return list(plans)
        async def create(db,**kw):
            await asyncio.sleep(0)
            item=plan(100);plans.append(item);return item
        with patch.object(Repo,'lock_school_plans',side_effect=lock), \
             patch.object(Repo,'create_school_plan',side_effect=create) as writes, \
             patch.object(Repo,'get_template',AsyncMock(return_value=NS(is_active=True))), \
             patch.object(Repo,'list_template_directions',AsyncMock(return_value=[])), \
             patch.object(Repo,'list_template_rows4_by_td_ids',AsyncMock(return_value=[])), \
             patch.object(Repo,'list_template_rows11_by_td_ids',AsyncMock(return_value=[])), \
             patch('app.modules.planning.services.school_plan_service.current_academic_year',return_value=CURRENT):
            results=await asyncio.gather(*(Service.create_plan_from_template(DB(),school_id=350,template_id=1,academic_year=CURRENT) for _ in range(2)))
        self.assertEqual([r.plan_id for r in results],[100,100])
        self.assertEqual(writes.await_count,1)
        self.assertEqual(len(plans),1)
        self.assertEqual(plans[0].status,'draft')

    async def test_double_activate_under_parent_lock_is_idempotent(self):
        import asyncio
        gate=asyncio.Lock();item=plan()
        class DB:
            held=False
            async def commit(self):self.held=False;gate.release()
            async def rollback(self):
                if self.held:self.held=False;gate.release()
        async def lock(db,*,school_id):
            await gate.acquire();db.held=True;return [item]
        async def activate(db,**kw):
            await asyncio.sleep(0);item.status='active';return True
        with patch.object(Repo,'lock_school_plans',side_effect=lock), \
             patch.object(Repo,'mark_plan_active',side_effect=activate) as writes, \
             patch.object(Repo,'lock_plan_months',AsyncMock(return_value=[])), \
             patch('app.modules.planning.services.school_plan_service.current_academic_year',return_value=CURRENT):
            await asyncio.gather(*(Service.activate_plan(DB(),school_id=350,plan_id=1) for _ in range(2)))
        self.assertEqual(writes.await_count,1)
        self.assertEqual(item.status,'active')


class RepositoryQueryRules(unittest.IsolatedAsyncioTestCase):
    async def test_postgresql_lock_order_and_scoped_activation_update(self):
        from sqlalchemy.dialects import postgresql
        captured=[]
        class Result:
            rowcount=1
            def scalar_one_or_none(self):return 350
            def scalars(self):return self
            def all(self):return []
        class DB:
            async def execute(self,stmt):
                captured.append(str(stmt.compile(dialect=postgresql.dialect(),compile_kwargs={'literal_binds':True})))
                return Result()
        db=DB()
        await Repo.lock_school_plans(db,school_id=350)
        await Repo.lock_plan_months(db,plan_id=1)
        await Repo.mark_plan_active(db,school_id=350,plan_id=1,academic_year=CURRENT)
        self.assertIn('FROM schools',captured[0])
        self.assertIn('schools.id = 350',captured[0])
        self.assertIn('school_plans.school_id = 350',captured[1])
        self.assertIn('school_month_plans.school_plan_id = 1',captured[2])
        for sql in captured[:3]:self.assertIn('FOR UPDATE',sql)
        self.assertIn("school_plans.status = 'draft'",captured[3])
        self.assertIn("school_plans.academic_year = '2026-2027'",captured[3])
        self.assertIn('school_plans.id = 1',captured[3])
        self.assertNotIn("'archived'",captured[3])


class ExistingMonthlyGuards(unittest.IsolatedAsyncioTestCase):
    async def test_wrong_month_year_is_rejected_before_creating_tasks(self):
        from app.modules.planning.services.month_plan_service import SchoolMonthlyPlanningService
        from app.modules.planning.repositories.month_plan_repository import SchoolMonthlyPlanRepo
        with patch.object(SchoolMonthlyPlanRepo,'get_school_plan_for_school',AsyncMock(return_value=plan(status='active'))), \
             patch.object(SchoolMonthlyPlanRepo,'get_or_create_month_plan',AsyncMock()) as create:
            for month,year in [(8,2027),(9,2025),(3,2026),(4,2026)]:
                with self.subTest(month=month,year=year),self.assertRaises(HTTPException) as cm:
                    await SchoolMonthlyPlanningService.get_or_create_draft(NS(),school_id=350,school_plan_id=1,month=month,year=year)
                self.assertEqual(cm.exception.status_code,400)
            create.assert_not_awaited()

    async def test_monthly_planning_requires_active_annual_plan(self):
        from app.modules.planning.services.month_plan_service import SchoolMonthlyPlanningService
        from app.modules.planning.repositories.month_plan_repository import SchoolMonthlyPlanRepo
        with patch.object(SchoolMonthlyPlanRepo,'get_school_plan_for_school',AsyncMock(return_value=plan())), \
             patch.object(SchoolMonthlyPlanRepo,'get_or_create_month_plan',AsyncMock()) as create:
            with self.assertRaises(HTTPException):
                await SchoolMonthlyPlanningService.get_or_create_draft(NS(),school_id=350,school_plan_id=1,month=8,year=2026)
            create.assert_not_awaited()


class ExplicitArchival(unittest.IsolatedAsyncioTestCase):
    async def test_archiving_finished_plan_retains_month_and_task_history(self):
        from app.modules.planning.repositories.month_plan_repository import SchoolMonthlyPlanRepo
        item=plan(year='2025-2026',status='active')
        db=NS(get=AsyncMock(return_value=item),commit=AsyncMock(),rollback=AsyncMock())
        with patch.object(Repo,'lock_school_plans',AsyncMock(return_value=[item])), \
             patch.object(Repo,'lock_plan_months',AsyncMock(return_value=[])) as lock, \
             patch.object(Repo,'set_school_plan_status',AsyncMock(return_value=True)) as status, \
             patch.object(SchoolMonthlyPlanRepo,'archive_month_plans_by_school_plan',AsyncMock(return_value=2)) as months, \
             patch('app.modules.planning.services.archive_service.planning_today',return_value=date(2026,8,1)):
            result=await Archive.archive_school_plan(db,plan_id=1,user=NS(role='school_admin',school_id=350))
            self.assertEqual(result.archived_month_plans,2)
            self.assertFalse(result.already_archived)
            status.assert_awaited_once_with(db,plan_id=1,school_id=350,status=PlanStatus.ARCHIVED)
            lock.assert_awaited_once()
            months.assert_awaited_once_with(db,school_plan_id=1)
            db.commit.assert_awaited_once()

if __name__=='__main__':unittest.main()
