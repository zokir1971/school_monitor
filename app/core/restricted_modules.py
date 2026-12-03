"""Gate unfinished modules using the authenticated global role, not workspace."""
from fastapi import Depends, HTTPException, Request

from app.core.feature_flags import restricted_modules_allowed
from app.modules.users.deps import get_current_user
from app.modules.users.models import User


async def require_restricted_modules(user: User = Depends(get_current_user), request: Request = None) -> User:
    if not restricted_modules_allowed(user):
        from app.core.i18n import resolve_language, normalize_language
        saved=user.get('ui_language') if isinstance(user,dict) else getattr(user,'ui_language',None)
        language=resolve_language(request,user) if request is not None else (normalize_language(saved) or 'ru')
        ru=language=='ru'
        raise HTTPException(status_code=403,detail=('Раздел пока недоступен для вашей школы или роли.' if ru else 'Бөлім мектебіңіз немесе рөліңіз үшін әзірге қолжетімсіз.'))
    return user


require_restricted_modules.feature_key = "superuser_modules"
