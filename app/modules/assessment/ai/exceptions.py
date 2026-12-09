# app/modules/assessment/ai/exceptions.py
from __future__ import annotations


class AIProviderError(RuntimeError):
    """
    Ошибка внешнего AI-провайдера.

    Изолирует application/service слои School Monitor
    от исключений конкретного SDK.
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "provider_error",
        request_id: str | None = None,
        provider_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code

        self.request_id = request_id
        self.provider_code = provider_code if isinstance(provider_code, str) else None
