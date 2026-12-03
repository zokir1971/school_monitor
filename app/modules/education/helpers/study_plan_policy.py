"""Exact decimal arithmetic; no normative hours are hard-coded."""
from decimal import Decimal,InvalidOperation

class StudyPlanError(ValueError):pass

def amount(value,maximum=5000):
    try:
        number=Decimal(str(value).strip().replace(',','.'))
        if not number.is_finite()or number<0 or number>maximum or number!=number.quantize(Decimal('.01')):raise InvalidOperation()
        return number.quantize(Decimal('.01'))
    except (ValueError,InvalidOperation):raise StudyPlanError('hours')from None

def applicable(version,school_class):
    return (getattr(version,'delivery','classroom')=='classroom'and version.status=='published'and version.language==school_class.instruction_language
        and version.grade==school_class.grade_level and version.track==(school_class.education_track or '')
        and version.year_from<=school_class.academic_year_start<=version.year_to)

def validate_allocations(version,norms,allocations,complete=True):
    if set(allocations)!={row.id for row in norms}:raise StudyPlanError('stale')
    weekly=Decimal(0);annual=Decimal(0)
    for row in norms:
        w,a=allocations[row.id]
        if w>row.weekly or a>row.annual or bool(w)!=bool(a):raise StudyPlanError('limits')
        if row.component=='invariant':
            if (w,a)!=(row.weekly,row.annual):raise StudyPlanError('invariant')
        else:
            if w*row.annual!=a*row.weekly:raise StudyPlanError('ratio')
            weekly+=w;annual+=a
    if weekly>version.variable_weekly or annual>version.variable_annual:raise StudyPlanError('budget')
    if complete and (weekly!=version.variable_weekly or annual!=version.variable_annual):raise StudyPlanError('budget')
