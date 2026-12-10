"""Link an authenticated school administrator to their exact local staff identity.

Caller owns the transaction. No role/assignment changes and no name matching.
"""
import re
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from app.modules.org.models import School
from app.modules.staff.models_staff_school import SchoolStaffMember
from app.modules.users.enums import UserRole
from app.modules.users.models import User


def eligible(user):
    return (user.role == UserRole.SCHOOL_ADMIN and user.is_active
            and user.school_id is not None)


async def inspect_link(db, user):
    """Read-only classification, also used for the administrator's explanation."""
    if not eligible(user):
        return 'not_applicable', None
    if not re.fullmatch(r'[0-9]{12}', user.iin or ''):
        return 'invalid_iin', None
    M = SchoolStaffMember.__table__.c
    if user.staff_member_id is not None:
        member = (await db.execute(select(M.id, M.school_id, M.is_active, M.iin).where(
            M.id == user.staff_member_id))).mappings().one_or_none()
        if member and member['school_id'] == user.school_id and member['iin'] == user.iin:
            return ('linked' if member['is_active'] else 'inactive_staff'), member['id']
        return 'invalid_link', None
    rows = (await db.execute(select(M.id, M.is_active).where(
        M.school_id == user.school_id, M.iin == user.iin).limit(2))).mappings().all()
    if not rows:
        return 'no_staff', None
    if len(rows) != 1:
        return 'ambiguous', None
    member = rows[0]
    if not member['is_active']:
        return 'inactive_staff', member['id']
    U = User.__table__.c
    owner = await db.scalar(select(U.id).where(U.staff_member_id == member['id']))
    if owner is not None:
        return 'occupied', member['id']
    return 'available', member['id']


async def ensure_link(db, user):
    """Run only after successful authentication, or inside code registration."""
    if not eligible(user) or user.staff_member_id is not None:
        return 'unchanged'
    if not re.fullmatch(r'[0-9]{12}', user.iin or ''):
        return 'invalid_iin'
    # Same lock order as school administrator registration/access management.
    await db.execute(select(School.__table__.c.id).where(
        School.__table__.c.id == user.school_id).with_for_update())
    U = User.__table__
    current = (await db.execute(select(U.c.role, U.c.is_active, U.c.school_id,
        U.c.staff_member_id, U.c.iin).where(U.c.id == user.id).with_for_update())).mappings().one_or_none()
    if not current or (current['role'] != UserRole.SCHOOL_ADMIN
            or not current['is_active'] or current['school_id'] != user.school_id
            or current['iin'] != user.iin):
        return 'changed'
    if current['staff_member_id'] is not None:
        await db.refresh(user, attribute_names=['staff_member_id'])
        return 'unchanged'
    state, member_id = await inspect_link(db, user)
    if state != 'available':
        return state
    M = SchoolStaffMember.__table__.c
    member = (await db.execute(select(M.id, M.school_id, M.iin, M.is_active).where(
        M.id == member_id).with_for_update())).mappings().one_or_none()
    if not member or (member['school_id'] != user.school_id
            or member['iin'] != user.iin or not member['is_active']):
        return 'changed'
    try:
        # A concurrent staff registration must not abort the administrator's login.
        async with db.begin_nested():
            changed = await db.scalar(update(U).where(
                U.c.id == user.id, U.c.staff_member_id.is_(None),
                U.c.role == UserRole.SCHOOL_ADMIN, U.c.is_active.is_(True),
                U.c.school_id == user.school_id, U.c.iin == user.iin,
            ).values(staff_member_id=member_id).returning(U.c.id))
    except IntegrityError:
        owner = await db.scalar(select(U.c.id).where(U.c.staff_member_id == member_id))
        if owner is None:
            raise
        return 'occupied'
    if changed is None:
        return 'changed'
    await db.refresh(user, attribute_names=['staff_member_id'])
    return 'linked'


MESSAGES = {
    'no_staff': (
        'Панель сотрудника пока недоступна: в списке сотрудников этой школы нет записи с вашим ИИН. Добавьте или загрузите свою запись, затем выйдите и войдите снова.',
        'Қызметкер панелі әзірге қолжетімсіз: осы мектептің қызметкерлер тізімінде сіздің ЖСН бойынша жазба жоқ. Жазбаңызды қосыңыз немесе жүктеңіз, содан кейін жүйеден шығып, қайта кіріңіз.'),
    'inactive_staff': (
        'Ваша запись сотрудника неактивна. Проверьте её в разделе «Сотрудники школы», затем войдите снова.',
        'Қызметкер ретіндегі жазбаңыз белсенді емес. Оны «Мектеп қызметкерлері» бөлімінде тексеріп, жүйеге қайта кіріңіз.'),
    'invalid_iin': (
        'Для доступа к панели сотрудника проверьте ИИН в своей учётной записи. Нужны ровно 12 цифр.',
        'Қызметкер панеліне кіру үшін есептік жазбаңыздағы ЖСН-ді тексеріңіз. Ол дәл 12 цифрдан тұруы керек.'),
    'available': (
        'Ваша запись сотрудника найдена. Выйдите из системы и войдите снова: связь установится автоматически.',
        'Қызметкер ретіндегі жазбаңыз табылды. Жүйеден шығып, қайта кіріңіз: байланыс автоматты түрде орнатылады.'),
}
CONFLICT = (
    'Связь с записью сотрудника требует проверки. Обратитесь к администратору системы: автоматическая привязка не выполнена.',
    'Қызметкер жазбасымен байланысты тексеру қажет. Жүйе әкімшісіне хабарласыңыз: автоматты байланыстыру орындалмады.')


def notice(state, language):
    if state in {'linked', 'not_applicable'}:
        return None
    return MESSAGES.get(state, CONFLICT)[0 if language == 'ru' else 1]
