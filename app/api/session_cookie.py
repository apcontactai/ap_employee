from fastapi import Response

from app.core.config import Settings


def set_browser_session_cookie(
    response: Response, *, raw_token: str, settings: Settings,
) -> None:
    """Place the opaque session secret only in the dedicated secure cookie."""

    response.set_cookie(
        key=settings.browser_session_cookie_name,
        value=raw_token,
        max_age=settings.browser_session_lifetime_seconds,
        path=settings.browser_session_cookie_path,
        secure=settings.browser_session_cookie_secure,
        httponly=True,
        samesite=settings.browser_session_cookie_samesite,
    )


def clear_browser_session_cookie(response: Response, *, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.browser_session_cookie_name,
        path=settings.browser_session_cookie_path,
        secure=settings.browser_session_cookie_secure,
        httponly=True,
        samesite=settings.browser_session_cookie_samesite,
    )
