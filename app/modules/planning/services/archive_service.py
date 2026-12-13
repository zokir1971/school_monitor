# app/modules/planning/services/archive_service.py
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.planning.enums import PlanStatus
from app.modules.planning.utils.academic_year import planning_today
from app.modules.planning.models_school import SchoolPlan
from app.modules.planning.repositories.month_plan_repository import (
    SchoolMonthlyPlanRepo,
)
from app.modules.planning.repositories.school_plan_repository import (
    SchoolPlanningRepo,
)
from app.modules.users.permissions import assert_can_edit_school


@dataclass(frozen=True, slots=True)
class ArchiveSchoolPlanResult:
    """
    Результат архивации учебного года школы.
    """

    plan_id: int
    school_id: int
    academic_year: str

    already_archived: bool
    archived_month_plans: int


class PlanningArchiveService:
    """
    Сервис архивации планирования ВШК.

    Архивация означает перевод структуры планирования
    учебного года в режим исторических данных.

    Архивируются:
        - SchoolPlan;
        - связанные SchoolMonthPlan.

    НЕ изменяются:
        - SchoolMonthPlanItem.status;
        - назначения исполнителей;
        - результаты выполнения;
        - документы;
        - отчёты;
        - PDF / QR;
        - результаты рассмотрения.

    Благодаря этому сохраняется фактическая история
    выполнения ВШК и статистика за учебный год.
    """

    @staticmethod
    async def archive_school_plan(
            db: AsyncSession,
            *,
            plan_id: int,
            user,
    ) -> ArchiveSchoolPlanResult:
        """
        Архивирует годовой план и все его месячные планы.

        Операция идемпотентна:
        повторная архивация уже архивного плана
        не считается ошибкой.

        Все изменения выполняются одной транзакцией.
        """

        plan = await db.get(SchoolPlan, plan_id)
        if plan is None:
            raise HTTPException(404, "Годовой план ВШК не найден.")
        school_id = plan.school_id
        assert_can_edit_school(user, school_id=school_id)
        try:
            plans = await SchoolPlanningRepo.lock_school_plans(db, school_id=school_id)
            plan = next((p for p in plans if p.id == plan_id), None)
            if plan is None:
                raise HTTPException(404, "Годовой план ВШК не найден.")
            already_archived = getattr(plan.status, "value", plan.status) == PlanStatus.ARCHIVED.value
            archived_month_plans = 0
            if not already_archived:
                PlanningArchiveService._validate_academic_year_is_finished(
                    plan.academic_year, today=planning_today(),
                )
                await SchoolPlanningRepo.lock_plan_months(db, plan_id=plan.id)
                archived_month_plans = await SchoolMonthlyPlanRepo.archive_month_plans_by_school_plan(
                    db, school_plan_id=plan.id,
                )
                updated = await SchoolPlanningRepo.set_school_plan_status(
                    db, plan_id=plan.id, school_id=school_id, status=PlanStatus.ARCHIVED,
                )
                if not updated:
                    raise HTTPException(404, "Годовой план ВШК не найден.")
            result = ArchiveSchoolPlanResult(
                plan_id=plan.id, school_id=school_id, academic_year=plan.academic_year,
                already_archived=already_archived, archived_month_plans=archived_month_plans,
            )
            await db.commit()
            return result
        except Exception:
            await db.rollback()
            raise

    @staticmethod
    def _validate_academic_year_is_finished(
            academic_year: str,
            *,
            today: date,
    ) -> None:
        """
        Запрещает ручную архивацию незавершённого
        учебного года.

        Ожидаемый формат:
            2025-2026
        """

        try:
            start_year_text, end_year_text = (
                academic_year.split("-", maxsplit=1)
            )

            start_year = int(start_year_text)
            end_year = int(end_year_text)

        except (ValueError, AttributeError):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Некорректный формат учебного года."
                ),
            )

        if end_year != start_year + 1:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Некорректный учебный год."
                ),
            )

        # Учебный год считаем завершённым после июня.
        academic_year_end = date(
            end_year,
            6,
            30,
        )

        if today <= academic_year_end:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Учебный год {academic_year} "
                    "ещё не завершён."
                ),
            )
