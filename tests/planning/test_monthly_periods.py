"""Period boundaries and preservation of existing monthly task history.

Run with: python -m unittest discover -s tests/planning -p test_monthly_periods.py
Only the persistence boundary is mocked. No database or API calls are made.
"""
import asyncio
from copy import deepcopy
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

from app.modules.planning.constants import ACADEMIC_MONTHS
from app.modules.planning.enums import PlanPeriodType
from app.modules.planning.utils.month_schedule import (
    MonthSchedule, draft_reconciliation, period_matches,
)


def module(name, **attributes):
    result = ModuleType(name)
    result.__dict__.update(attributes)
    return result


class PeriodRulesTest(unittest.TestCase):
    def test_monthly_is_september_through_may_for_dicts_and_orm_rows(self):
        for kind in ('monthly', PlanPeriodType.MONTHLY):
            for row in ({'period_type': kind}, NS(period_type=kind)):
                self.assertEqual(
                    {m for m in range(1, 13) if period_matches(row, m)},
                    {1, 2, 3, 4, 5, 9, 10, 11, 12},
                )

    def test_full_year_keeps_august_and_june(self):
        self.assertEqual(ACADEMIC_MONTHS, (8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6))
        for kind in ('all_year', PlanPeriodType.ALL_YEAR):
            self.assertEqual(
                {m for m in range(1, 13) if period_matches({'period_type': kind}, m)},
                {1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12},
            )

    def test_explicit_months_can_still_select_august_and_june(self):
        self.assertTrue(period_matches({'period_type': 'month', 'period_value_int': 8}, 8))
        self.assertTrue(period_matches({'period_type': 'month', 'period_value_int': 6}, 6))
        row = {'period_type': 'months', 'period_values': '8, 9, 6'}
        self.assertEqual({m for m in range(1, 13) if period_matches(row, m)}, {6, 8, 9})

    def test_quarters_exclusions_and_invalid_months_keep_their_rules(self):
        for quarter, months in ((1, {9, 10}), (2, {11, 12}), (3, {1, 2, 3}), (4, {4, 5})):
            row = {'period_type': 'quarter', 'period_value_int': quarter}
            self.assertEqual({m for m in range(1, 13) if period_matches(row, m)}, months)
        for kind in ('monthly', 'all_year', 'month', 'months', 'quarter'):
            row = {'period_type': kind, 'period_value_int': 8, 'period_values': '8,9'}
            for month in (0, 7, 13):
                self.assertFalse(period_matches(row, month))
            self.assertFalse(period_matches(dict(row, is_excluded=True), 8))


class MonthlySnapshotTest(unittest.TestCase):
    @staticmethod
    def snapshot(month, status='draft', annual_status='active'):
        return dict(
            plan=dict(month=month, status=status, annual_status=annual_status, school_plan_id=3),
            schedule_sources={1: {'period_type': 'monthly'}, 2: {'period_type': 'all_year'}},
            completed_quarter_ids=[], assignments=[],
            items=[
                dict(id=101, source_row11_id=1, is_included=True, status='todo', real_history=False),
                dict(id=102, source_row11_id=1, is_included=True, status='done', real_history=True),
                dict(id=103, source_row11_id=1, is_included=False, status='todo', real_history=False),
                dict(id=104, source_row11_id=2, is_included=True, status='todo', real_history=False),
            ],
        )

    def evaluate(self, data):
        name = 'app.modules.planning.repositories.month_plan_repository'
        # All source/quarter information is supplied by the existing batched snapshot.
        # Any unexpected DB access fails because this stub has no query methods.
        with patch.dict(sys.modules, {name: module(name, SchoolMonthlyPlanRepo=object)}):
            return asyncio.run(MonthSchedule.evaluate(None, data))

    def test_august_and_june_keep_protected_history_and_only_reconcile_unused_drafts(self):
        for month in (8, 6):
            data = self.snapshot(month)
            before = deepcopy(data)
            schedule = self.evaluate(data)
            self.assertEqual(schedule['eligible_ids'], {104})
            self.assertEqual(schedule['visible_ids'], {101, 102, 104})
            self.assertEqual(schedule['warning_ids'], {101, 102})
            self.assertEqual(schedule['hidden_ids'], {103})
            self.assertEqual(draft_reconciliation(data, schedule), {101})
            self.assertEqual(data, before)

    def test_september_and_may_include_monthly_tasks(self):
        for month in (9, 5):
            data = self.snapshot(month)
            schedule = self.evaluate(data)
            self.assertEqual(schedule['eligible_ids'], {101, 102, 103, 104})
            self.assertEqual(schedule['warning_ids'], set())
            self.assertEqual(draft_reconciliation(data, schedule), set())

    def test_active_plans_are_not_auto_reconciled(self):
        data = self.snapshot(8, status='active')
        before = deepcopy(data)
        self.assertEqual(draft_reconciliation(data, self.evaluate(data)), set())
        self.assertEqual(data, before)

    def test_monthly_and_annual_archives_keep_existing_visibility(self):
        for status, annual_status in (('archived', 'active'), ('draft', 'archived')):
            data = self.snapshot(8, status=status, annual_status=annual_status)
            before = deepcopy(data)
            schedule = self.evaluate(data)
            self.assertEqual(schedule['visible_ids'], {101, 102, 103, 104})
            self.assertEqual(schedule['warning_ids'], set())
            self.assertEqual(draft_reconciliation(data, schedule), set())
            self.assertEqual(data, before)


class MonthBuilderTest(unittest.TestCase):
    def build(self, month):
        import app
        path = Path(next(iter(app.__path__))) / 'modules/planning/services/month_plan_builder.py'
        rows = [
            NS(id=1, period_type=PlanPeriodType.MONTHLY, period_value_int=None, period_values=None, review_places=[], review_place=None),
            NS(id=2, period_type=PlanPeriodType.ALL_YEAR, period_value_int=None, period_values=None, review_places=[], review_place=None),
            NS(id=3, period_type=PlanPeriodType.MONTH, period_value_int=8, period_values=None, review_places=[], review_place=None),
            NS(id=4, period_type=PlanPeriodType.MONTHS, period_value_int=None, period_values='6,9', review_places=[], review_place=None),
            NS(id=5, period_type=PlanPeriodType.QUARTER, period_value_int=None, period_values=None, review_places=[], review_place=None),
        ]
        calls = []

        async def create(db, *, source_row11_ids, **kwargs):
            calls.append((tuple(source_row11_ids), kwargs['default_included']))
            return [NS(id=100+n, source_row11_id=n) for n in source_row11_ids]

        source_repo = NS(list_source_rows11_for_school_plan=AsyncMock(return_value=rows),
                         list_previously_completed_quarter_source_ids=AsyncMock(return_value=set()),
                         create_items_bulk=create)
        place_repo = NS(lock_plan=AsyncMock(return_value={'status': 'active'}), legacy_places=lambda value: set())
        item_repo = NS(create_month_item_review_places_bulk=AsyncMock())
        stubs = {
            'sqlalchemy': module('sqlalchemy'),
            'sqlalchemy.ext': module('sqlalchemy.ext'),
            'sqlalchemy.ext.asyncio': module('sqlalchemy.ext.asyncio', AsyncSession=object),
            'app.modules.planning.models_month_plan': module('models_month_plan', SchoolMonthPlanItem=object),
            'app.modules.planning.models_school': module('models_school', SchoolPlanRow11=object),
            'app.modules.planning.repositories.month_plan_repository': module('month_plan_repository', SchoolMonthlyPlanRepo=source_repo, SchoolMonthPlanItemRepo=item_repo),
            'app.modules.planning.repositories.review_place_sync_repo': module('review_place_sync_repo', ReviewPlaceSyncRepo=place_repo),
        }
        db = NS(flush=AsyncMock())
        with patch.dict(sys.modules, stubs):
            spec = importlib.util.spec_from_file_location('_monthly_period_builder_test', path)
            builder = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(builder)
            asyncio.run(builder.MonthPlanBuilder.build_items(db, school_plan_id=3, month_plan_id=41, month=month))
        db.flush.assert_awaited_once()
        self.assertEqual(len({i for ids, included in calls for i in ids}), sum(len(ids) for ids, included in calls))
        return calls

    def test_august_builder_creates_full_year_and_explicit_august_only(self):
        self.assertEqual(self.build(8), [((3, 2), True)])

    def test_june_builder_creates_full_year_and_explicit_june_only(self):
        self.assertEqual(self.build(6), [((4, 2), True)])

    def test_september_builder_creates_monthly_full_year_and_quarter_candidates(self):
        self.assertEqual(self.build(9), [((4, 1, 2), True), ((5,), False)])


if __name__ == '__main__':
    unittest.main()
