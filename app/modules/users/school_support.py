"""Request-local school scope for an authenticated superuser, never an account update."""
import secrets
import time
from types import SimpleNamespace
from urllib.parse import urlsplit
from fastapi import HTTPException
from starlette.datastructures import FormData
from sqlalchemy import select
from sqlalchemy.orm import raiseload
from app.modules.org.models import School
from app.modules.users.enums import UserRole
from app.core.access_session import csrf_token

SESSION_KEY = "super_school_support477"
TTL = 8 * 60 * 60
WRITE_METHODS = frozenset(("POST", "PUT", "PATCH", "DELETE"))
PREFIXES = ("/planning/school", "/staff/school", "/education", "/school-admin",
            "/staff/tasks", "/staff/reviews", "/staff/assessment", "/assessment/work-plans",
            "/assessment/work-assignments", "/assessment/diagnostics",
            "/planning/data/school", "/planning/data/month")
EXACT = frozenset(("/dashboards/l3", "/statistics", "/statistics/", "/statistics/execution", "/monitoring/staff-rating"))


def scoped_path(path):
    return path in EXACT or any(path == p or path.startswith(p + "/") for p in PREFIXES)


class SchoolSupportUser:
    """Identity and role belong to the actor; only the request's school is overridden.

    Delegated SQLAlchemy state lets existing refresh(user) calls refresh the actual
    account after rollback. No school/role value is assigned to that ORM account.
    """
    __slots__ = ("_actor", "_school", "_identity")
    def __init__(self, actor, school):
        object.__setattr__(self, "_actor", actor)
        object.__setattr__(self, "_identity", {name:getattr(actor,name,None) for name in ("id","role","full_name","username","ui_language","is_active")})
        object.__setattr__(self, "_school", SimpleNamespace(id=school.id, name=school.name, district_id=getattr(school,"district_id",None), settlement=getattr(school,"settlement",None)))
    @property
    def school_id(self):return self._school.id
    @property
    def school(self):return self._school
    @property
    def staff_member_id(self):return None
    @property
    def staff_member(self):return None
    @property
    def district_id(self):return None
    @property
    def region_id(self):return None
    def __getattr__(self, name):
        if name in self._identity:return self._identity[name]
        return getattr(self._actor, name)
    def __setattr__(self, name, value):raise AttributeError("School support actor is read-only")


def new_selection(user, school_id):
    if user.role != UserRole.SUPERUSER or not user.is_active:raise HTTPException(403)
    return dict(actor_id=user.id, school_id=school_id, issued_at=int(time.time()),
                context_id=secrets.token_hex(16), token=secrets.token_hex(32))


def valid_selection(value, user, now=None):
    return (isinstance(value, dict) and value.get("actor_id") == user.id
            and type(value.get("school_id")) is int and value["school_id"] > 0
            and type(value.get("issued_at")) is int
            and 0 <= (int(time.time()) if now is None else now) - value["issued_at"] <= TTL
            and isinstance(value.get("token"), str) and len(value["token"]) == 64
            and isinstance(value.get("context_id"), str) and len(value["context_id"]) == 32)


def expired(request):
    request.session.pop(SESSION_KEY, None)
    if request.method == "GET":
        raise HTTPException(303, headers={"Location": "/super/school-access"})
    raise HTTPException(409, "Выберите школу заново и обновите страницу. / Мектепті қайта таңдап, бетті жаңартыңыз.")


async def apply_school_support(request, db, user):
    path = request.url.path
    if user.role != UserRole.SUPERUSER:
        request.session.pop(SESSION_KEY, None)
        return user
    value = request.session.get(SESSION_KEY)
    shared = path == "/planning/data/preview" or path.startswith("/planning/data/operations/")
    is_scoped = scoped_path(path) or (shared and value is not None)
    if not valid_selection(value, user):
        if value is not None:request.session.pop(SESSION_KEY, None)
        if is_scoped:expired(request)
        return user
    school = await db.scalar(select(School).options(raiseload("*")).where(School.id == value["school_id"]))
    if school is None:
        request.session.pop(SESSION_KEY, None)
        if is_scoped:expired(request)
        return user
    request.state.school_support = dict(school_id=school.id, school_name=school.name,
        actor_id=user.id, actor_name=user.full_name, context_id=value["context_id"], token=value["token"], csrf=csrf_token(request))
    if not is_scoped:return user
    supplied_school = request.query_params.get("school_id")
    if supplied_school is not None and supplied_school != str(school.id):
        raise HTTPException(409, "Выбрана другая школа. Обновите страницу. / Басқа мектеп таңдалған. Бетті жаңартыңыз.")
    if request.method in WRITE_METHODS:
        received = request.headers.get("X-School-Support-Token")
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip()
        if content_type in ("application/x-www-form-urlencoded", "multipart/form-data"):
            form = await request.form()
            values = form.getlist("school_support_token")
            if received is None and len(values) == 1:received = values[0]
            sid = form.get("school_id")
            if sid is not None and str(sid) != str(school.id):received = None
            # Transport metadata must not enter strict business DTOs/import parsers.
            request._form = FormData((k,v) for k,v in form.multi_items() if k != "school_support_token")
        origin = request.headers.get("origin")
        if origin and (urlsplit(origin).scheme, urlsplit(origin).netloc) != (request.url.scheme, request.url.netloc):
            received = None
        if not isinstance(received, str) or not secrets.compare_digest(received, value["token"]):
            raise HTTPException(409, "Контекст школы изменился. Обновите страницу перед сохранением. / Мектеп контексті өзгерді. Сақтау алдында бетті жаңартыңыз.")
    request.scope["_school_support_audit477"] = dict(actor_user_id=user.id, school_id=school.id,
        context_id=value["context_id"], path=path[:300], method=request.method[:10])
    return SchoolSupportUser(user, school)
