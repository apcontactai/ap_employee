from __future__ import annotations

from app.ai.extraction import GeminiExtractionService, InvoiceExtractionService
from app.core.config import get_settings


def get_extraction_service() -> InvoiceExtractionService:
    settings = get_settings()

    if settings.app_environment == "testing":
        raise RuntimeError(
            "Testing must inject a fake extraction service instead of Gemini."
        )

    if not settings.gemini_api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is required to use the Gemini extraction service."
        )

    return GeminiExtractionService(
        api_key=settings.gemini_api_key.get_secret_value(),
        model_name=settings.gemini_model,
    )