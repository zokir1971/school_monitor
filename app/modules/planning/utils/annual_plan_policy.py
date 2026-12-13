"""Rules shared by annual-plan writes and their user interface."""
from dataclasses import dataclass
from app.modules.planning.utils.academic_year import current_academic_year, normalize_academic_year


class AnnualPlanPolicyError(ValueError):
    def __init__(self, code, *, current="", year="", plan_id=None):
        self.code, self.current, self.year, self.plan_id = code, current, year, plan_id
        super().__init__(self.localized("ru"))

    def localized(self, language):
        messages = {
            "year": (
                f"Создать и активировать план можно только на текущий учебный год {self.current}. Обновите страницу.",
                f"Жоспарды тек ағымдағы {self.current} оқу жылына құрып, белсендіруге болады. Бетті жаңартыңыз."),
            "active": (
                f"У школы уже есть активный план на {self.year}. Откройте его. Для перехода к новому году сначала архивируйте завершённый план.",
                f"Мектепте {self.year} оқу жылына белсенді жоспар бар. Сол жоспарды ашыңыз. Жаңа оқу жылына өту үшін аяқталған жоспарды алдымен мұрағаттаңыз."),
            "existing": (
                f"План на {self.current} уже существует. Откройте существующий план; повторное создание недоступно.",
                f"{self.current} оқу жылына жоспар бар. Бар жоспарды ашыңыз; қайта құруға болмайды."),
            "state": (
                "Активировать можно только черновик текущего учебного года. Архивный план доступен для просмотра.",
                "Тек ағымдағы оқу жылының жобасын белсендіруге болады. Мұрағатталған жоспар тек қарауға қолжетімді."),
            "calendar": (
                "В плане есть месяцы с неверным календарным годом. Активация остановлена. Обратитесь к администратору.",
                "Жоспарда күнтізбелік жылы қате көрсетілген айлар бар. Белсендіру тоқтатылды. Әкімшіге хабарласыңыз."),
            "conflict": (
                "Обнаружено несколько рабочих планов. Создание и активация остановлены. Обратитесь к администратору.",
                "Бірнеше жұмыс жоспары анықталды. Құру және белсендіру тоқтатылды. Әкімшіге хабарласыңыз."),
        }
        return messages[self.code][0 if language == "ru" else 1]


def status_value(plan):
    return getattr(plan.status, "value", plan.status)


def require_current_year(value, *, current=None):
    current = current or current_academic_year()
    year = current if value is None else normalize_academic_year(value, allow_default=False)
    if year != current:
        raise AnnualPlanPolicyError("year", current=current, year=year)
    return year


@dataclass(frozen=True)
class AnnualPlanState:
    kind: str
    plan: object = None


def creation_state(plans, current):
    active = [p for p in plans if status_value(p) == "active"]
    if len(active) > 1:
        return AnnualPlanState("conflict")
    if active:
        return AnnualPlanState("active", active[0])
    same_year = [p for p in plans if p.academic_year == current]
    if len(same_year) > 1:
        return AnnualPlanState("conflict")
    if same_year:
        plan = same_year[0]
        return AnnualPlanState("draft" if status_value(plan) == "draft" else "existing", plan)
    return AnnualPlanState("new")


def require_activation(plan, plans, current):
    require_current_year(plan.academic_year, current=current)
    if status_value(plan) not in ("draft", "active"):
        raise AnnualPlanPolicyError("state", current=current, plan_id=plan.id)
    state = creation_state(plans, current)
    if state.kind == "conflict":
        raise AnnualPlanPolicyError("conflict", current=current)
    other = next((p for p in plans if p.id != plan.id and status_value(p) == "active"), None)
    if other is not None:
        raise AnnualPlanPolicyError("active", year=other.academic_year, plan_id=other.id)


def require_month_calendar(months, current):
    start, end = map(int, current.split("-"))
    for month in months:
        if month.month not in (8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6) or month.year != (start if month.month >= 8 else end):
            raise AnnualPlanPolicyError("calendar", current=current)
