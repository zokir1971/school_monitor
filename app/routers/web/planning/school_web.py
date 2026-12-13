# app/routers/web/planning/school_web.py
from __future__ import annotations
from app.core.planning_profile import measure_export_phase

from app.modules.planning.services.direction_sample_service import load_direction_samples

from typing import cast
from urllib.parse import urlencode
from app.modules.planning.services.annual_row_inclusion_service import set_excluded, delete_custom_row
from app.modules.planning.services.annual_row_notices import notice_query, read_notice
from app.core.i18n import resolve_language
from app.core.ui_locale_context import ui_locale

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import raiseload
from starlette.responses import HTMLResponse, RedirectResponse

from app.db.session import get_db
from app.modules.org.models import School
from app.modules.planning.enums import PlanStatus, ResponsibleRole, ReviewPlace
from app.modules.planning.models_school import SchoolPlan, SchoolPlanRow11, SchoolPlanRow4
from app.modules.planning.repositories.school_plan_repository import SchoolPlanningRepo
from app.modules.planning.schemas.school_plan_row11_schemas import SchoolPlanRow11UpdateDTO
from app.modules.planning.services.plan_export_service import SchoolPlanExportService
from app.modules.planning.services.school_plan_service import (
    SchoolPlanEditService,
    SchoolPlanningService,
    SchoolRowsService,
)
from app.modules.planning.validators import normalize_months_text_to_list
from app.modules.planning.utils.academic_year import (
    AcademicYearError, current_academic_year, normalize_academic_year,
    browse_years,
)
from app.modules.planning.utils.annual_plan_policy import (
    AnnualPlanPolicyError, creation_state, require_activation,
)
from app.modules.reports.enums import DocumentType
from app.modules.users.deps import require_roles
from app.modules.users.enums import UserRole
from app.modules.users.models import User
from app.routers.web.helpers.render import render
from app.routers.web.web_common import templates
from app.utils.plan_vshk_pdf import ApprovalMeta
from app.modules.planning.utils.plan_pdf_worker import (
    PdfQueueBusy, PdfWorkerUnavailable, build_plan_pdf, snapshot_plan_pdf,
)

router = APIRouter(prefix="/planning/school", tags=["Planning.School.Web"])


# =========================================================
# helpers (убираем дублирование)
# =========================================================
def _normalize_academic_year(v: str | None) -> str:
    return normalize_academic_year(v)


def _normalize_tab(v: str | None) -> str:
    v = (v or "my").strip()
    return v if v in ("my", "active", "archive") else "my"


def _require_school_id(user) -> int:
    school_id = getattr(user, "school_id", None)
    if not school_id:
        raise HTTPException(status_code=400, detail="У пользователя не задана school_id")
    return int(school_id)


async def _get_school_or_400(db: AsyncSession, *, school_id: int) -> School:
    school = await db.get(School, school_id, options=[raiseload("*")])
    if school is None:
        raise HTTPException(status_code=400, detail="Школа пользователя не найдена")
    return cast(School, school)


async def _get_plan_or_404(
        db: AsyncSession,
        *,
        plan_id: int,
        school_id: int,
) -> SchoolPlan:
    plan: SchoolPlan | None = await SchoolPlanningRepo.get_school_plan(
        db,
        plan_id=plan_id,
        school_id=school_id,
    )
    if plan is None:
        raise HTTPException(status_code=404, detail="План не найден")
    return plan


def _pick_active_plan(
        plans: list[SchoolPlan],
) -> SchoolPlan | None:
    """
    Возвращает текущий рабочий план школы.

    Приоритет:
    1. ACTIVE
    2. DRAFT
    """

    for plan in plans:
        if plan.status == PlanStatus.ACTIVE:
            return plan

    for plan in plans:
        if plan.status == PlanStatus.DRAFT:
            return plan

    return None


def _dashboard_context(*, user, school, school_plans, templates_active, year,
                       current_year, tab="my", create_year=None,
                       confirmed=False, template_id=None, error=None, year_error=False):
    all_plans = [plan for plan in school_plans if plan.academic_year == year]
    status_filter = {"active": "active", "archive": "archived"}.get(tab)
    plans = (all_plans if status_filter is None else
             [plan for plan in all_plans if plan.status == status_filter])
    state = creation_state(school_plans, current_year)
    activatable_ids = set()
    for plan in school_plans:
        if getattr(plan.status, "value", plan.status) != "draft":
            continue
        try:
            require_activation(plan, school_plans, current_year)
        except (AnnualPlanPolicyError, AcademicYearError):
            continue
        activatable_ids.add(plan.id)
    return {
        "user": user, "school": school, "academic_year": year, "tab": tab,
        "templates_active": templates_active,
        "active_template_id": (template_id if template_id is not None else
                               templates_active[0].id if templates_active else None),
        "plans": plans, "active_plan": _pick_active_plan(all_plans),
        "PlanStatus": PlanStatus, "current_academic_year": current_year,
        "academic_year_choices": browse_years(current_year, year, school_plans),
        "create_academic_year": current_year,
        "creation_state": state, "activatable_ids": activatable_ids,
        "error": error, "academic_year_error": year_error,
    }


def row_months_selected(row) -> set[int]:
    pv = getattr(row, "period_values", None)
    if not pv:
        return set()
    return set(normalize_months_text_to_list(pv))


MONTH_NAMES = {
    1: "Қаңтар", 2: "Ақпан", 3: "Наурыз", 4: "Сәуір",
    5: "Мамыр", 6: "Маусым", 7: "Шілде", 8: "Тамыз",
    9: "Қыркүйек", 10: "Қазан", 11: "Қараша", 12: "Желтоқсан",
}


# -----------------------------
# 1) Dashboard (HTML)
# -----------------------------
@router.get(
    "/",
    name="school_dashboard",
)
async def school_dashboard(
        request: Request,
        academic_year: str | None = None,
        tab: str | None = None,
        db: AsyncSession = Depends(get_db),
        user=Depends(
            require_roles(UserRole.SCHOOL_ADMIN)
        ),
):
    """Open the current VSHK year by default; explicit filters preserve history."""
    current_year = current_academic_year()
    try:
        year = normalize_academic_year(academic_year) if (academic_year or "").strip() else current_year
    except AcademicYearError as exc:
        raise HTTPException(400, exc.localized(resolve_language(request, user))) from exc
    school_id = _require_school_id(user)
    school = await _get_school_or_400(db, school_id=school_id)
    templates_active = await SchoolPlanningRepo.list_active_templates(db)
    school_plans = await SchoolPlanningRepo.list_school_plans(db, school_id=school_id)
    return render(
        templates, request, "planning/school/school_dashboard.html",
        _dashboard_context(user=user, school=school, school_plans=school_plans,
            templates_active=templates_active, year=year, current_year=current_year,
            tab=_normalize_tab(tab)),
    )


# -----------------------------
# 2) Create plan from template
# -----------------------------
@router.post("/create")
async def school_create_plan(
        request: Request,
        template_id: int = Form(...),
        academic_year: str | None = Form(None),
        db: AsyncSession = Depends(get_db),
        user=Depends(require_roles(UserRole.SCHOOL_ADMIN)),
):
    school_id = _require_school_id(user)
    lang = resolve_language(request, user)
    try:
        result = await SchoolPlanningService.create_plan_from_template(
            db, school_id=school_id, template_id=template_id, academic_year=academic_year,
        )
    except (AnnualPlanPolicyError, AcademicYearError) as exc:
        error = exc.localized(lang)
    except ValueError as exc:
        error = str(exc)
    else:
        return RedirectResponse(url=f"/planning/school/plan/{result.plan_id}", status_code=303)

    # The service rolls back rejected writes, expiring ORM objects.
    await db.refresh(user)
    school = await _get_school_or_400(db, school_id=school_id)
    templates_active = await SchoolPlanningRepo.list_active_templates(db)
    school_plans = await SchoolPlanningRepo.list_school_plans(db, school_id=school_id)
    current_year = current_academic_year()
    return render(
        templates, request, "planning/school/school_dashboard.html",
        _dashboard_context(user=user, school=school, school_plans=school_plans,
            templates_active=templates_active, year=current_year, current_year=current_year,
            template_id=template_id, error=error, year_error=True),
        status_code=409,
    )

# -----------------------------
# 3) View plan (choose direction)
# -----------------------------
@router.get("/plan/{plan_id}", name="school_plan_view")
async def school_plan_view(
        request: Request,
        plan_id: int,
        db: AsyncSession = Depends(get_db),
        user=Depends(require_roles(UserRole.SCHOOL_ADMIN)),
):
    school_id = _require_school_id(user)

    plan = await _get_plan_or_404(db, plan_id=plan_id, school_id=school_id)

    # направления из шаблона
    tds = await SchoolPlanningRepo.list_plan_directions(
        db, template_id=plan.template_id
    )

    current = current_academic_year()
    plans = await SchoolPlanningRepo.list_school_plans(db, school_id=school_id)
    activation_error = None
    can_activate = False
    if getattr(plan.status, "value", plan.status) == "draft":
        try:
            require_activation(plan, plans, current)
        except (AnnualPlanPolicyError, AcademicYearError) as exc:
            activation_error = exc.localized(resolve_language(request, user))
        else:
            can_activate = True

    return render(
        templates,
        request,
        "planning/school/plan_view.html",
        {
            "user": user,
            "plan": plan,
            "template_directions": tds,
            "can_activate": can_activate, "activation_error": activation_error,
            "MONTH_NAMES": MONTH_NAMES,
        },
    )


@router.get(
    "/{plan_id}/direction/{direction_id}",
    name="school_direction_edit",
)
async def school_direction_edit(
        request: Request,
        plan_id: int,
        direction_id: int,
        db: AsyncSession = Depends(get_db),
        user=Depends(require_roles(UserRole.SCHOOL_ADMIN)),
):
    """
    Страница направления годового плана ВШК.

    Показывает:
    - строки направления;
    - период выполнения;
    - места рассмотрения;
    - итоговые документы.

    Редактирование строки row11 выполняется
    на отдельной странице.
    """

    school_id = _require_school_id(user)

    plan = await _get_plan_or_404(
        db,
        plan_id=plan_id,
        school_id=school_id,
    )

    dto = await SchoolPlanEditService.get_direction_data(
        db,
        plan_id=plan_id,
        direction_id=direction_id,
        user=user,
    )

    # =====================================================
    # Данные для read-only отображения rows11
    # =====================================================

    template_samples = await load_direction_samples(
        db, template_id=plan.template_id, direction_id=direction_id, rows=dto.rows11,
    )

    row_months_map: dict[int, list[int]] = {}
    row_required_docs_map: dict[int, list[str]] = {}
    row_review_places_map: dict[int, list[str]] = {}

    for row in dto.rows11:
        period_values = (
                getattr(row, "period_values", None) or ""
        ).strip()

        row_months_map[row.id] = (
            normalize_months_text_to_list(period_values)
            if period_values
            else []
        )

        row_required_docs_map[row.id] = [
            item.document_type.value
            for item in (row.required_documents or [])
        ]

        row_review_places_map[row.id] = [
            item.review_place.value
            for item in (row.review_places or [])
        ]

    # =====================================================
    # Render
    # =====================================================

    return render(
        templates,
        request,
        "planning/school/direction_edit.html",
        {
            "user": user,
            "plan": plan,
            "direction_id": direction_id,
            "direction": dto.direction,
            "rows4": dto.rows4,
            "rows11": dto.rows11,
            "excluded_rows4": dto.excluded_rows4,
            "excluded_rows11": dto.excluded_rows11,
            "row_notice": read_notice(request, user),

            # Период
            "MONTH_NAMES": MONTH_NAMES,
            "row_months_selected": row_months_map,
            "template_samples": template_samples,

            # Итоговые документы
            "document_types": list(DocumentType),
            "row_required_docs_map": row_required_docs_map,

            # Места рассмотрения
            "review_places": list(ReviewPlace),
            "row_review_places_map": row_review_places_map,
        },
    )


@router.get(
    "/{plan_id}/direction/{direction_id}/rows11/{row11_id}/edit",
    name="school_row11_edit",
    response_class=HTMLResponse,
)
async def school_row11_edit(
        request: Request,
        plan_id: int,
        direction_id: int,
        row11_id: int,
        db: AsyncSession = Depends(get_db),
        user: User = Depends(
            require_roles(UserRole.SCHOOL_ADMIN)
        ),
):
    """
    Страница полного редактирования одной задачи
    годового плана ВШК.
    """

    school_id = _require_school_id(user)

    # План должен принадлежать школе пользователя.
    await _get_plan_or_404(
        db,
        plan_id=plan_id,
        school_id=school_id,
    )

    page = await SchoolPlanEditService.get_row11_edit_page(
        db,
        row11_id=row11_id,
        user=user,
    )

    # Защита от подстановки plan_id / direction_id в URL.
    if (
            page.plan_id != plan_id
            or page.direction_id != direction_id
    ):
        raise HTTPException(
            status_code=404,
            detail="Тапсырма табылмады.",
        )

    return render(
        templates,
        request,
        "planning/school/row11_edit.html",
        {
            "user": user,
            "page": page,
            "MONTH_NAMES": MONTH_NAMES,
        },
    )


@router.post(
    "/{plan_id}/direction/{direction_id}/rows11/{row11_id}/edit",
    name="school_row11_update",
)
async def school_row11_update(
        request: Request,
        plan_id: int,
        direction_id: int,
        row11_id: int,

        topic: str = Form(...),
        content_language: str | None = Form(default=None),
        content_revision: str = Form(default=""),
        goal: str = Form(default=""),
        control_object: str = Form(default=""),
        control_type: str = Form(default=""),
        methods: str = Form(default=""),

        deadlines: str = Form(default=""),
        second_control: str = Form(default=""),

        period_type: str = Form(...),
        month: int | None = Form(default=None),
        period_values: str = Form(default=""),

        responsible_roles: list[str] = Form(default=[]),
        review_places: list[str] = Form(default=[]),
        required_document_types: list[str] = Form(default=[]),

        db: AsyncSession = Depends(get_db),
        user: User = Depends(
            require_roles(UserRole.SCHOOL_ADMIN)
        ),
):
    """
    Полное сохранение одной задачи годового плана ВШК.
    """

    school_id = _require_school_id(user)

    await _get_plan_or_404(
        db,
        plan_id=plan_id,
        school_id=school_id,
    )

    # Сначала получаем страницу/контекст строки,
    # чтобы проверить принадлежность plan + direction.
    page = await SchoolPlanEditService.get_row11_edit_page(
        db,
        row11_id=row11_id,
        user=user,
    )

    if (
            page.plan_id != plan_id
            or page.direction_id != direction_id
    ):
        raise HTTPException(
            status_code=404,
            detail="Тапсырма табылмады.",
        )

    data = SchoolPlanRow11UpdateDTO(
        topic=topic,
        content_language=content_language,
        content_revision=content_revision,

        goal=goal,
        control_object=control_object,
        control_type=control_type,
        methods=methods,

        deadlines=deadlines,
        second_control=second_control,

        period_type=period_type,
        month=month,
        period_values=period_values,

        responsible_roles=responsible_roles,
        review_places=review_places,
        required_document_types=required_document_types,
    )

    try:
        await SchoolPlanEditService.update_row11(
            db,
            row11_id=row11_id,
            data=data,
            user=user,
        )

        await db.commit()

    except Exception:
        await db.rollback()
        raise

    redirect_url = request.url_for(
        "school_direction_edit",
        plan_id=plan_id,
        direction_id=direction_id,
    )

    return RedirectResponse(
        url=f"{redirect_url}#row11-{row11_id}",
        status_code=303,
    )


# -----------------------------
# 5) Add row4 / row11
# -----------------------------
@router.post("/{plan_id}/direction/{direction_id}/rows4/add")
async def school_add_row4(
        plan_id: int,
        direction_id: int,
        db: AsyncSession = Depends(get_db),
        user=Depends(require_roles(UserRole.SCHOOL_ADMIN)),
):
    # план проверять здесь необязательно (add_row проверит по school_id),
    # но чтобы сообщение было "План не найден" и URL не светил — оставляем прежнюю логику
    school_id = _require_school_id(user)
    await _get_plan_or_404(db, plan_id=plan_id, school_id=school_id)

    await SchoolRowsService.add_row(
        db,
        school_plan_id=plan_id,
        direction_id=direction_id,
        kind="row4",
        school_id=school_id,
    )

    return RedirectResponse(
        url=f"/planning/school/{plan_id}/direction/{direction_id}",
        status_code=303,
    )


@router.post("/{plan_id}/direction/{direction_id}/rows11/add")
async def school_add_row11(
        plan_id: int,
        direction_id: int,
        db: AsyncSession = Depends(get_db),
        user=Depends(require_roles(UserRole.SCHOOL_ADMIN)),
):
    school_id = _require_school_id(user)
    await _get_plan_or_404(db, plan_id=plan_id, school_id=school_id)

    await SchoolRowsService.add_row(
        db,
        school_plan_id=plan_id,
        direction_id=direction_id,
        kind="row11",
        school_id=school_id,
    )

    return RedirectResponse(
        url=f"/planning/school/{plan_id}/direction/{direction_id}",
        status_code=303,
    )


# -----------------------------
# 6) Delete rows_11, rows_11
# -----------------------------
async def _annual_row_action(request, db, user, plan_id, direction_id, operation):
    url = f"/planning/school/{plan_id}/direction/{direction_id}"
    token = ui_locale.set(resolve_language(request, user))
    try:
        try:
            await operation()
            await db.commit()
        except HTTPException as exc:
            await db.rollback()
            if exc.status_code != 409:
                raise
            url += "?" + urlencode(notice_query(exc))
        except Exception:
            await db.rollback()
            raise
        return RedirectResponse(url=url, status_code=303)
    finally:
        ui_locale.reset(token)


@router.post("/{plan_id}/direction/{direction_id}/rows4/{row_id}/delete")
async def school_delete_row4(request: Request, plan_id: int, direction_id: int, row_id: int,
        db: AsyncSession = Depends(get_db), user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    return await _annual_row_action(request, db, user, plan_id, direction_id, lambda: delete_custom_row(
        db, plan_id=plan_id, direction_id=direction_id, row_id=row_id, kind='rows4', user=user))


@router.post("/{plan_id}/direction/{direction_id}/rows11/{row_id}/delete")
async def school_delete_row11(request: Request, plan_id: int, direction_id: int, row_id: int,
        db: AsyncSession = Depends(get_db), user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    return await _annual_row_action(request, db, user, plan_id, direction_id, lambda: delete_custom_row(
        db, plan_id=plan_id, direction_id=direction_id, row_id=row_id, kind='rows11', user=user))


@router.post("/{plan_id}/direction/{direction_id}/{kind}/{row_id}/exclude", name="school_annual_row_exclude")
async def school_annual_row_exclude(request: Request, plan_id: int, direction_id: int, kind: str, row_id: int,
        db: AsyncSession = Depends(get_db), user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    return await _annual_row_action(request, db, user, plan_id, direction_id, lambda: set_excluded(
        db, plan_id=plan_id, direction_id=direction_id, row_id=row_id, kind=kind, excluded=True, user=user))


@router.post("/{plan_id}/direction/{direction_id}/{kind}/{row_id}/restore", name="school_annual_row_restore")
async def school_annual_row_restore(request: Request, plan_id: int, direction_id: int, kind: str, row_id: int,
        db: AsyncSession = Depends(get_db), user=Depends(require_roles(UserRole.SCHOOL_ADMIN))):
    return await _annual_row_action(request, db, user, plan_id, direction_id, lambda: set_excluded(
        db, plan_id=plan_id, direction_id=direction_id, row_id=row_id, kind=kind, excluded=False, user=user))


# -----------------------------
# 7) Save direction
# -----------------------------
@router.post("/{plan_id}/direction/{direction_id}/save")
async def school_save_direction(
        request: Request,
        plan_id: int,
        direction_id: int,
        db: AsyncSession = Depends(get_db),
        user=Depends(require_roles(UserRole.SCHOOL_ADMIN)),
):
    school_id = _require_school_id(user)
    await _get_plan_or_404(db, plan_id=plan_id, school_id=school_id)

    form = await request.form()

    await SchoolPlanEditService.save_rows4(
        db, plan_id=plan_id, direction_id=direction_id, form=form, user=user
    )
    await SchoolPlanEditService.save_rows11(
        db, plan_id=plan_id, direction_id=direction_id, form=form, user=user
    )

    return RedirectResponse(
        url=f"/planning/school/{plan_id}/direction/{direction_id}",
        status_code=303,
    )


# -----------------------------
# 8) Preview / PDF
# -----------------------------
def build_role_labels_kz() -> dict[str, str]:
    # у ResponsibleRole есть label_kz
    return {role.value: role.label_kz for role in ResponsibleRole.__members__.values()}


@router.get("/{plan_id}/preview", name="school_plan_preview", response_class=HTMLResponse)
async def school_plan_preview(
        request: Request,
        plan_id: int,
        db: AsyncSession = Depends(get_db),
        user: User = Depends(require_roles(UserRole.SCHOOL_ADMIN)),
):
    with measure_export_phase("export_data"):
        dto = await SchoolPlanExportService.get_full_plan(db, school_plan_id=plan_id, user=user)
    if not dto:
        raise HTTPException(status_code=404, detail="План не найден")

    with measure_export_phase("preview_render"):
        return render(
            templates,
            request,
            "planning/school/plan_preview.html",
            {
                "user": user,
                "plan": dto.plan,
                "directions": dto.directions,
                "meta": dto.meta,
                "MONTH_NAMES": MONTH_NAMES,  # месяцы
                "ROLE_LABELS": build_role_labels_kz(),  # роли (человеческие подписи)
            },
        )


@router.get("/{plan_id}/pdf", name="school_plan_pdf", response_class=Response)
async def school_plan_pdf(
        plan_id: int,
        db: AsyncSession = Depends(get_db),
        user: User = Depends(require_roles(UserRole.SCHOOL_ADMIN)),
):
    with measure_export_phase("export_data"):
        dto = await SchoolPlanExportService.get_full_plan(db, school_plan_id=plan_id, user=user)
    if not dto:
        raise HTTPException(status_code=404, detail="План не найден")

    meta = ApprovalMeta(
        district_name=dto.meta.district_name,
        school_name=dto.meta.school_name,
        director_fio=dto.meta.director_fio,
        director_position="Директор школы",
        approve_title="УТВЕРЖДАЮ",
    )
    document = snapshot_plan_pdf(dto)
    filename = f"plan_vshk_{document.plan.academic_year}_{document.plan.id}.pdf"
    # The export is a read-only GET. Release its transaction/connection before
    # waiting for a PDF slot; the process receives only a scalar snapshot.
    await db.close()
    try:
        with measure_export_phase("pdf_render"):
            pdf_bytes = await build_plan_pdf(document, meta=meta)
    except (PdfQueueBusy, PdfWorkerUnavailable):
        raise HTTPException(
            status_code=503,
            detail="Сервис формирования PDF временно недоступен. Повторите загрузку через несколько секунд. / "
                   "PDF дайындау қызметі уақытша қолжетімсіз. Бірнеше секундтан кейін қайталап көріңіз.",
            headers={"Retry-After": "3"},
        ) from None

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# -----------------------------
# 9) Activate plan
# -----------------------------
@router.post("/{plan_id}/activate", name="school_plan_activate")
async def school_plan_activate(
        request: Request,
        plan_id: int,
        db: AsyncSession = Depends(get_db),
        user=Depends(require_roles(UserRole.SCHOOL_ADMIN)),
):
    school_id = _require_school_id(user)

    lang = resolve_language(request, user)
    try:
        await SchoolPlanningService.activate_plan(db, plan_id=plan_id, school_id=school_id)
    except (AnnualPlanPolicyError, AcademicYearError) as exc:
        error = exc.localized(lang)
        await db.refresh(user)
        school = await _get_school_or_400(db, school_id=school_id)
        school_plans = await SchoolPlanningRepo.list_school_plans(db, school_id=school_id)
        templates_active = await SchoolPlanningRepo.list_active_templates(db)
        current = current_academic_year()
        return render(
            templates, request, "planning/school/school_dashboard.html",
            _dashboard_context(user=user, school=school, school_plans=school_plans,
                templates_active=templates_active, year=current, current_year=current,
                error=error, year_error=True), status_code=409,
        )

    return RedirectResponse(
        request.url_for("school_plan_view", plan_id=plan_id),
        status_code=303,
    )
