"""Academic years for VSHK: the planning cycle starts on 1 August."""
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class AcademicYearError(ValueError):
    def __init__(self, code, *, year='', current=''):
        self.code, self.year, self.current = code, year, current
        super().__init__(self.localized('ru'))

    def localized(self, language):
        if self.code == 'confirmation':
            return (
                f'Вы выбрали {self.year}, текущий учебный год — {self.current}. '
                'Подтвердите создание плана за другой учебный год.'
                if language == 'ru' else
                f'Сіз {self.year} оқу жылын таңдадыңыз, ағымдағы оқу жылы — {self.current}. '
                'Басқа оқу жылына жоспар құруды растаңыз.'
            )
        return (
            'Укажите учебный год в формате ГГГГ-ГГГГ: второй год должен быть следующим за первым.'
            if language == 'ru' else
            'Оқу жылын ЖЖЖЖ-ЖЖЖЖ пішімінде көрсетіңіз: екінші жыл бірінші жылдан кейінгі жыл болуы керек.'
        )


def planning_today():
    try:
        zone = ZoneInfo('Asia/Qyzylorda')
    except ZoneInfoNotFoundError:
        zone = timezone(timedelta(hours=5))
    return datetime.now(zone).date()


def current_academic_year(today: date | None = None):
    today = today if today is not None else planning_today()
    start = today.year if today.month >= 8 else today.year - 1
    return f'{start:04d}-{start + 1:04d}'


def normalize_academic_year(value, *, allow_default=True, today=None):
    if value is None or (isinstance(value, str) and not value.strip()):
        if allow_default:
            return current_academic_year(today)
        raise AcademicYearError('format')
    if not isinstance(value, str):
        raise AcademicYearError('format')
    value = value.strip().replace('–', '-').replace('—', '-')
    match = re.fullmatch(r'([0-9]{4})-([0-9]{4})', value)
    if not match:
        raise AcademicYearError('format')
    start, end = map(int, match.groups())
    if not 1900 <= start < 9999 or end != start + 1:
        raise AcademicYearError('format')
    return value


def require_year_confirmation(year, *, current, confirmed):
    if year != current and confirmed is not True:
        raise AcademicYearError('confirmation', year=year, current=current)


def browse_years(current, selected, plans):
    years = {current, selected}
    for plan in plans:
        try:
            years.add(normalize_academic_year(plan.academic_year, allow_default=False))
        except AcademicYearError:
            continue
    return sorted(years, reverse=True)
