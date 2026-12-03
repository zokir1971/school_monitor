# app/routers/web/staff/__init__.py

from fastapi import APIRouter
from .school_staff_web import router as school_staff_router

router = APIRouter()
router.include_router(school_staff_router)

from .school_admin_access_web import router as admin_access_router
router.include_router(admin_access_router)
