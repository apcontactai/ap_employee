from fastapi import Response

from app.core.config import Settings


OIDC_LOGIN_COOKIE_NAME = "ap_oidc_login"
OIDC_LOGIN_COOKIE_PATH = "/api/v1/auth/callback"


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


def set_oidc_login_cookie(
    response: Response, *, correlation_token: str, settings: Settings,
) -> None:
    """Bind one short-lived OIDC transaction to the initiating browser."""

    response.set_cookie(
        key=OIDC_LOGIN_COOKIE_NAME,
        value=correlation_token,
        max_age=settings.oidc_login_transaction_lifetime_seconds,
        path=OIDC_LOGIN_COOKIE_PATH,
        secure=settings.browser_session_cookie_secure,
        httponly=True,
        samesite="lax",
    )


def clear_oidc_login_cookie(response: Response, *, settings: Settings) -> None:
    response.delete_cookie(
        key=OIDC_LOGIN_COOKIE_NAME,
        path=OIDC_LOGIN_COOKIE_PATH,
        secure=settings.browser_session_cookie_secure,
        httponly=True,
        samesite="lax",
    )
