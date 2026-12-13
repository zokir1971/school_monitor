"""Read-only subject choices. School/year/class are explicit; history is never inferred.

Approved plans override published-plan fallback per class. IDs remain catalogue IDs;
course names never become fake subjects. No transaction ownership or lazy relations.
"""
from datetime import datetime, timedelta, timezone
from sqlalchemy import select, func
from app.modules.education.models import Subject, SubjectCategory, SchoolClass, SchoolClassSubjectTeacher
from app.modules.education.models_study_plans import (
    CurriculumVersion as Version, CurriculumVersionLine as Norm,
    SchoolStudyPlan as Plan, SchoolStudyPlanLine as Allocation,
    SchoolStudyPlanCourse as Course, SchoolCourseTeacher as CourseTeacher,
)
from app.modules.education.models_home_education import (
    HomeEducation as Period, HomeStudyPlan as HomePlan, HomeStudyPlanLine as HomeLine,
    HomeTeacherAssignment as HomeTeacher,
)


class SubjectChoices(list):
    by_class = None


def current_year():
    day = datetime.now(timezone(timedelta(hours=5))).date()
    return day.year if day.month >= 9 else day.year - 1


def subject_name(item, language='kk'):
    def field(key):
        return item.get(key) if isinstance(item, dict) else getattr(item, key, None)
    languages = ('ru', 'kz') if language == 'ru' else ('kz', 'ru')
    for prefix in ('name_', 'subject_name_'):
        for code in languages:
            value = field(prefix + code)
            if value:
                return value
    return field('subject_name') or field('name') or field('code') or field('subject_code') or '—'


def school_kind_code(value):
    value = ' '.join(str(value or '').split()).casefold()
    aliases = {
        'general': {'general', 'общеобразовательные классы', 'общеобразовательная',
                    'общеобразовательная школа', 'жалпы білім беретін мектеп'},
        'small': {'small', 'малокомплектная', 'малокомплектная школа', 'шағын жинақты мектеп'},
        'profile': {'profile', 'профильная', 'профильная школа'},
        'specialized': {'specialized', 'специализированная', 'специализированная школа'},
        'special': {'special', 'специальная', 'специальная школа'},
    }
    return next((code for code, names in aliases.items() if value in names), value)


def subject_order():
    # Scalar subquery works with existing Subject-only queries without extra joins.
    category = select(SubjectCategory.sort_order).where(SubjectCategory.id == Subject.category_id).scalar_subquery()
    return (func.coalesce(category, 10000), Subject.sort_order, Subject.id)


async def catalogue(db, *, school_kind='', version_id=None, grade=None, has_goals=False):
    query = select(Subject)
    if school_kind or version_id or grade:
        norms = select(Norm.subject_id).join(Version, Version.id == Norm.version_id)
        if school_kind:
            norms = norms.where(Version.school_kind == school_kind)
        if version_id:
            norms = norms.where(Version.id == version_id)
        if grade:
            norms = norms.where(Version.grade == grade)
        query = query.where(Subject.id.in_(norms))
    if has_goals:
        from app.modules.assessment.models import LearningObjective as Goal
        goals = select(Goal.subject_id)
        if grade:
            goals = goals.where(Goal.grade_level == grade)
        query = query.where(Subject.id.in_(goals))
    return list((await db.scalars(query.order_by(*subject_order()))).all())



async def objective_subjects(db, *, school_kind='', instruction_language='', grade=None, has_goals=False):
    """Reference goals use their own catalogue, not an exact school TUP subject ID.

    A grade alone never requires a TUP. With explicit school/language filters,
    generic foreign-language lines also cover English/German/French goal subjects.
    The source programme's technical language must not hide English objectives.
    """
    subjects = await catalogue(db)
    if has_goals:
        from app.modules.assessment.models import LearningObjective as Goal
        goals = select(Goal.subject_id)
        if grade:
            goals = goals.where(Goal.grade_level == grade)
        goal_ids = set((await db.scalars(goals)).all())
        subjects = [s for s in subjects if s.id in goal_ids]
    if not school_kind and not instruction_language:
        return subjects
    query = select(Norm.subject_id).join(Version, Version.id == Norm.version_id)
    if school_kind:
        query = query.where(Version.school_kind == school_kind)
    if instruction_language:
        query = query.where(Version.language == instruction_language)
    if grade:
        query = query.where(Version.grade == grade)
    allowed = set((await db.scalars(query)).all())
    from app.modules.education.services.foreign_language_service import generic
    from app.modules.education.helpers.curriculum_policy import canonical_role
    all_subjects = await catalogue(db)
    if any(s.id in allowed and generic(s) for s in all_subjects):
        allowed.update(s.id for s in all_subjects if canonical_role(s.curriculum_role) == 'english'
                       and not generic(s))
    return [s for s in subjects if s.id in allowed]

def choose_rows(classes, versions, plans, allocations, norms, school_kind):
    """Pure selection policy, also exercised with multi-school/year fixtures."""
    result = []
    by_version = {}
    for n in norms:
        by_version.setdefault(n.version_id, []).append(n)
    for cls in classes:
        history = [p for p in plans if p.class_id == cls.id]
        approved = next((p for p in history if p.status == 'approved'), None)
        if approved:
            result.extend((cls.id, n.subject_id, n.component, n.id) for a in allocations
                          if a.plan_id == approved.id and a.weekly > 0
                          for n in by_version.get(approved.version_id, [])
                          if n.id == a.version_line_id and a.version_id == approved.version_id)
            continue
        candidates = [v for v in versions if v.status == 'published' and v.delivery == 'classroom'
                      and school_kind_code(v.school_kind) == school_kind_code(school_kind) and v.grade == cls.grade_level
                      and v.language == cls.instruction_language and v.track == (cls.education_track or '')
                      and v.year_from <= cls.academic_year_start <= v.year_to]
        draft = next((p for p in history if p.status == 'draft'), None)
        if draft:
            candidates = [v for v in candidates if v.id == draft.version_id]
        else:
            families = {}
            for v in candidates:
                if v.code not in families or v.revision > families[v.code].revision:
                    families[v.code] = v
            candidates = list(families.values())
        for v in candidates:
            result.extend((cls.id, n.subject_id, n.component, n.id) for n in by_version.get(v.id, [])
                          if n.weekly > 0)
    return result


async def school_subjects(db, school_id, year, *, class_id=None, staff_member_id=None,
                          preserve_ids=(), grade=None, teaching_scope=False, class_ids=None, assessment_only=False):
    if not school_id or not 2000 <= int(year) <= 2100:
        raise ValueError('Неверная школа или учебный год.')
    classes_query = select(SchoolClass).where(
        SchoolClass.school_id == school_id, SchoolClass.academic_year_start == year,
        SchoolClass.is_active.is_(True))
    if class_id is not None:
        classes_query = classes_query.where(SchoolClass.id == class_id)
    if grade is not None:
        classes_query = classes_query.where(SchoolClass.grade_level == grade)
    if class_ids is not None:
        classes_query = classes_query.where(SchoolClass.id.in_(class_ids))
    classes = list((await db.scalars(classes_query)).all())
    ids = [c.id for c in classes]
    if (class_id is not None and not classes) or (class_ids is not None and set(ids)!=set(class_ids)):
        raise ValueError('Класс недоступен в выбранной школе и учебном году.')
    from app.modules.org.school_classification import effective
    profiles = await effective(db, [school_id], year)
    profile = profiles.get(school_id)
    kind = profile.school_kind if profile else None
    versions = list((await db.scalars(select(Version).where(
        Version.year_from <= year, Version.year_to >= year))).all())
    plans = list((await db.scalars(select(Plan).where(
        Plan.school_id == school_id, Plan.class_id.in_(ids),
        Plan.status.in_(['approved', 'draft'])).order_by(Plan.revision.desc()))).all())
    allocations = list((await db.scalars(select(Allocation).where(
        Allocation.plan_id.in_([p.id for p in plans if p.status == 'approved'])))).all())
    home = list((await db.execute(select(HomeLine, Norm, Period.school_class_id).join(
        HomePlan, (HomePlan.id == HomeLine.plan_id) & (HomePlan.version_id == HomeLine.version_id)).join(
        Period, (Period.id == HomePlan.period_id) & (Period.school_id == HomePlan.school_id)).join(
        Norm, (Norm.id == HomeLine.version_line_id) & (Norm.version_id == HomeLine.version_id)).where(
        HomePlan.school_id == school_id, HomePlan.status == 'approved',
        Period.academic_year_start == year, Period.school_id == school_id,
        Period.school_class_id.in_(ids), Period.is_cancelled.is_(False), HomeLine.weekly > 0))).all())
    norms = list((await db.scalars(select(Norm).where(
        Norm.version_id.in_({v.id for v in versions} | {p.version_id for p in plans})))).all())
    rows = choose_rows(classes, versions, plans, allocations, norms, kind)
    rows.extend((cid, n.subject_id, n.component, n.id) for a, n, cid in home)
    from app.modules.education.services.foreign_language_service import mapping
    mapped = await mapping(db, school_id, year)
    rows = [(cid, mapped.get(sid, sid), component, order) for cid, sid, component, order in rows]
    if staff_member_id is not None:
        # All three assignment types are tied to this school's staff identity.
        from app.modules.staff.models_staff_school import SchoolStaffMember as Staff
        staff = await db.scalar(select(Staff.id).where(
            Staff.id == staff_member_id, Staff.school_id == school_id, Staff.is_active.is_(True)))
        if staff is None:
            if teaching_scope:
                return []
            empty = SubjectChoices()
            empty.by_class = {str(c.id): [] for c in classes}
            return empty
        standard = (await db.execute(select(SchoolClassSubjectTeacher.school_class_id,
                                           SchoolClassSubjectTeacher.subject_id).where(
            SchoolClassSubjectTeacher.school_id == school_id,
            SchoolClassSubjectTeacher.school_class_id.in_(ids),
            SchoolClassSubjectTeacher.staff_member_id == staff_member_id,
            SchoolClassSubjectTeacher.is_active.is_(True),
            SchoolClassSubjectTeacher.unassigned_at.is_(None)))).all()
        course = (await db.execute(select(CourseTeacher.school_class_id, Norm.subject_id).join(
            Course, Course.id == CourseTeacher.course_id).join(Allocation, Allocation.id == Course.plan_line_id).join(
            Plan, (Plan.id == Allocation.plan_id) & (Plan.version_id == Allocation.version_id)).join(
            Norm, (Norm.id == Allocation.version_line_id) & (Norm.version_id == Allocation.version_id)).where(
            CourseTeacher.school_id == school_id, Plan.school_id == school_id,
            CourseTeacher.school_class_id == Plan.class_id, Plan.class_id.in_(ids), Plan.status == 'approved',
            Course.weekly > 0, Allocation.weekly > 0,
            CourseTeacher.staff_member_id == staff_member_id, CourseTeacher.is_active.is_(True),
            CourseTeacher.unassigned_at.is_(None)))).all()
        home_assignments = (await db.execute(select(Period.school_class_id, Norm.subject_id).join(
            HomeTeacher, (HomeTeacher.period_id == Period.id) & (HomeTeacher.school_id == Period.school_id)).join(
            Norm, Norm.id == HomeTeacher.version_line_id).join(
            HomeLine, (HomeLine.version_line_id == Norm.id) & (HomeLine.version_id == Norm.version_id)).join(
            HomePlan, (HomePlan.id == HomeLine.plan_id) & (HomePlan.version_id == HomeLine.version_id)
            & (HomePlan.period_id == Period.id) & (HomePlan.school_id == Period.school_id)).where(
            HomePlan.status == 'approved', HomeLine.weekly > 0,
            HomeTeacher.school_id == school_id, HomeTeacher.staff_member_id == staff_member_id,
            HomeTeacher.is_active.is_(True), HomeTeacher.unassigned_at.is_(None),
            Period.school_class_id.in_(ids), Period.academic_year_start == year,
            Period.is_cancelled.is_(False)))).all()
        allowed = {(cid, mapped.get(sid, sid)) for cid, sid in [*standard, *course, *home_assignments]}
        rows = [r for r in rows if (r[0], r[1]) in allowed]
        preserve_ids = ()  # Historical display is a different, explicitly owned query.
    rank = {}
    for cid, sid, component, order in rows:
        rank[sid] = min(rank.get(sid, (2, 10**12)), (component == 'variable', order))
    # Only callers with previously validated historical ownership may preserve IDs.
    subject_query = select(Subject).where(
        (Subject.id.in_(rank) & Subject.is_active.is_(True)) | Subject.id.in_(set(preserve_ids)))
    if assessment_only:
        subject_query = subject_query.where(Subject.assessment_enabled.is_(True))
    subjects = list((await db.scalars(subject_query.order_by(*subject_order()))).all())
    categories = dict((await db.execute(select(SubjectCategory.id, SubjectCategory.sort_order))).all())
    ordered = sorted(subjects, key=lambda s: (rank.get(s.id, (2, 10**12))[0],
        categories.get(s.category_id, 10000), rank.get(s.id, (2, 10**12))[1],
        s.sort_order, s.id))
    if teaching_scope:
        by_class = {c.id: c for c in classes}
        seen = set()
        output = []
        for subject in ordered:
            for cid, sid, component, order in rows:
                key = (sid, by_class[cid].grade_level)
                if sid != subject.id or key in seen:
                    continue
                seen.add(key)
                output.append(dict(subject_id=sid, subject_code=subject.code,
                    subject_name_kz=subject.name_kz, subject_name_ru=subject.name_ru,
                    grade_level=key[1]))
        return output
    choices = SubjectChoices(ordered)
    members = {c.id: set() for c in classes}
    for cid, sid, component, order in rows:
        members[cid].add(sid)
    choices.by_class = {str(c.id): [s.id for s in ordered if s.id in members[c.id]] for c in classes}
    return choices



async def for_user(db, user, year=None, *, grade=None, teaching_scope=False, assessment_only=False):
    role = str(getattr(user.role, 'value', user.role))
    if role not in {'school_admin', 'school_staff', 'teacher'} and not (role == 'superuser' and getattr(user,'school_id',None)):
        return [s for s in await catalogue(db) if s.is_active and (not assessment_only or s.assessment_enabled)]
    sid = getattr(user, 'school_id', None)
    if not sid:
        return []
    staff_id = None
    if role in {'school_staff', 'teacher'}:
        from app.modules.staff.models_staff_school import SchoolStaffMember as Staff
        staff_id = getattr(user, 'staff_member_id', None)
        staff_id = await db.scalar(select(Staff.id).where(
            Staff.school_id == sid, Staff.id == staff_id, Staff.is_active.is_(True)))
        if staff_id is None:
            return []
    return await school_subjects(db, sid, year or current_year(), grade=grade, staff_member_id=staff_id, teaching_scope=teaching_scope, assessment_only=assessment_only)
