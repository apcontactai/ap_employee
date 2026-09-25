from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.identity import (
    HumanPrincipal,
    get_human_principal,
    require_unambiguous_human_credentials,
)
from app.api.session_cookie import (
    OIDC_LOGIN_COOKIE_NAME,
    clear_browser_session_cookie,
    clear_oidc_login_cookie,
    set_browser_session_cookie,
    set_oidc_login_cookie,
)
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.domain.models import ExternalHumanIdentity, User
from app.security.oidc import InvalidIdToken, OidcProviderUnavailable
from app.security.oidc_browser import (
    OidcBrowserClient,
    OidcBrowserClientConfiguration,
    OidcCodeExchangeRejected,
)
from app.services.browser_session import (
    BrowserSessionAuthenticationError,
    BrowserSessionError,
    browser_session_is_active,
    csrf_token_matches,
    get_browser_session_by_token,
    issue_csrf_token,
    revoke_browser_session,
    create_browser_session,
)
from app.services.oidc_login import (
    OidcLoginTransactionError,
    build_frontend_redirect,
    consume_oidc_login_transaction,
    create_oidc_login_transaction,
    decrypt_pkce_verifier,
    oidc_nonce_matches,
)


router = APIRouter(prefix="/auth", tags=["authentication"])


@lru_cache(maxsize=16)
def _cached_oidc_browser_client(
    configuration: OidcBrowserClientConfiguration,
) -> OidcBrowserClient:
    return OidcBrowserClient(configuration)


def get_oidc_browser_client(settings: Settings) -> OidcBrowserClient:
    if (
        not settings.oidc_issuer
        or not settings.oidc_client_id
        or settings.oidc_client_secret is None
    ):
        raise OidcProviderUnavailable("OIDC browser login is not configured.")
    discovery_url = settings.oidc_discovery_url or (
        settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration"
    )
    return _cached_oidc_browser_client(OidcBrowserClientConfiguration(
        issuer=settings.oidc_issuer,
        client_id=settings.oidc_client_id,
        client_secret=settings.oidc_client_secret,
        discovery_url=discovery_url,
        allowed_algorithms=settings.oidc_algorithm_allowlist,
        clock_skew_seconds=settings.oidc_clock_skew_seconds,
        http_timeout_seconds=settings.oidc_http_timeout_seconds,
        jwks_cache_seconds=settings.oidc_jwks_cache_seconds,
        require_https=settings.app_environment not in {"development", "testing"},
    ))


def _require_browser_login_configuration(settings: Settings) -> None:
    if (
        settings.oidc_redirect_uri is None
        or settings.browser_frontend_origin is None
        or settings.oidc_login_transaction_key is None
    ):
        raise OidcProviderUnavailable("OIDC browser login is not configured.")


def _callback_error(
    settings: Settings, status_code: int, detail: str,
) -> JSONResponse:
    response = JSONResponse({"detail": detail}, status_code=status_code)
    clear_oidc_login_cookie(response, settings=settings)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _single_query_value(request: Request, name: str) -> str | None:
    values = request.query_params.getlist(name)
    return values[0] if len(values) == 1 else None


@router.post("/development-login", status_code=status.HTTP_204_NO_CONTENT)
def development_login(
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> Response:
    if (
        settings.app_environment != "development"
        or not settings.development_auth_enabled
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")

    user_id = settings.development_browser_user_id
    if user_id is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Development authentication is not configured.",
        )

    if db.get(User, user_id) is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Development authentication is not configured.",
        )

    try:
        browser_session = create_browser_session(
            db,
            settings,
            user_id=user_id,
            audit_mechanism="development_browser_login",
        )
        db.commit()
    except BrowserSessionError as error:
        db.rollback()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Development authentication is unavailable.",
        ) from error
    except Exception:
        db.rollback()
        raise

    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    set_browser_session_cookie(
        response,
        raw_token=browser_session.raw_token,
        settings=settings,
    )
    response.headers["Cache-Control"] = "no-store"
    return response

@router.get("/login", response_class=RedirectResponse)
def login(
    request: Request,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> Response:
    return_targets = request.query_params.getlist("return_to")
    if len(return_targets) > 1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Login request is invalid.")
    return_path = (
        return_targets[0] if return_targets else settings.browser_post_login_path
    )
    try:
        _require_browser_login_configuration(settings)
        client = get_oidc_browser_client(settings)
        transaction = create_oidc_login_transaction(
            db, settings, return_path=return_path
        )
        authorization_url = client.authorization_url(
            redirect_uri=settings.oidc_redirect_uri,
            state=transaction.state,
            nonce=transaction.nonce,
            code_challenge=transaction.code_challenge,
        )
        db.commit()
    except OidcLoginTransactionError as error:
        db.rollback()
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Login request is invalid.",
        ) from error
    except OidcProviderUnavailable as error:
        db.rollback()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Authentication service is temporarily unavailable.",
        ) from error
    except Exception:
        db.rollback()
        raise

    response = RedirectResponse(authorization_url, status_code=status.HTTP_302_FOUND)
    set_oidc_login_cookie(
        response,
        correlation_token=transaction.browser_correlation_token,
        settings=settings,
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/callback")
def callback(
    request: Request,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> Response:
    state_value = _single_query_value(request, "state")
    correlation_token = request.cookies.get(OIDC_LOGIN_COOKIE_NAME)
    if state_value is None or correlation_token is None:
        return _callback_error(
            settings, status.HTTP_400_BAD_REQUEST, "Login callback is invalid."
        )

    try:
        _require_browser_login_configuration(settings)
        transaction = consume_oidc_login_transaction(
            db,
            state=state_value,
            browser_correlation_token=correlation_token,
        )
        db.commit()
    except OidcLoginTransactionError:
        db.rollback()
        return _callback_error(
            settings, status.HTTP_400_BAD_REQUEST, "Login callback is invalid."
        )
    except Exception:
        db.rollback()
        return _callback_error(
            settings,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Login could not be completed.",
        )

    code_values = request.query_params.getlist("code")
    provider_errors = request.query_params.getlist("error")
    if (
        len(code_values) != 1
        or provider_errors
        or not code_values[0]
        or len(code_values[0]) > 4096
        or any(ord(character) < 33 for character in code_values[0])
    ):
        return _callback_error(
            settings, status.HTTP_400_BAD_REQUEST, "Login callback is invalid."
        )

    try:
        pkce_verifier = decrypt_pkce_verifier(settings, transaction)
        verified = get_oidc_browser_client(settings).exchange_code(
            code=code_values[0],
            redirect_uri=settings.oidc_redirect_uri,
            pkce_verifier=pkce_verifier,
        )
    except OidcProviderUnavailable:
        return _callback_error(
            settings,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Authentication service is temporarily unavailable.",
        )
    except (OidcCodeExchangeRejected, InvalidIdToken, OidcLoginTransactionError):
        return _callback_error(
            settings, status.HTTP_401_UNAUTHORIZED, "Login authentication failed."
        )

    if not oidc_nonce_matches(transaction.nonce_digest, verified.nonce):
        return _callback_error(
            settings, status.HTTP_401_UNAUTHORIZED, "Login authentication failed."
        )

    try:
        user = db.scalar(
            select(User)
            .join(ExternalHumanIdentity, ExternalHumanIdentity.user_id == User.id)
            .where(
                ExternalHumanIdentity.issuer == verified.issuer,
                ExternalHumanIdentity.subject == verified.subject,
            )
        )
    except Exception:
        db.rollback()
        return _callback_error(
            settings,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Login could not be completed.",
        )
    if user is None:
        return _callback_error(
            settings,
            status.HTTP_403_FORBIDDEN,
            "Authenticated identity is not authorized for this application.",
        )

    try:
        redirect_url = build_frontend_redirect(settings, transaction.return_path)
        browser_session = create_browser_session(
            db,
            settings,
            user_id=user.id,
            audit_mechanism="oidc_authorization_code_pkce",
        )
        db.commit()
    except (OidcLoginTransactionError, BrowserSessionError):
        db.rollback()
        return _callback_error(
            settings,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Login could not be completed.",
        )
    except Exception:
        db.rollback()
        return _callback_error(
            settings,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Login could not be completed.",
        )

    response = RedirectResponse(redirect_url, status_code=status.HTTP_303_SEE_OTHER)
    set_browser_session_cookie(
        response, raw_token=browser_session.raw_token, settings=settings
    )
    clear_oidc_login_cookie(response, settings=settings)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/csrf")
def get_csrf_token(
    request: Request,
    response: Response,
    _: Annotated[HumanPrincipal, Depends(get_human_principal)],
    db: Session = Depends(get_db),
) -> dict[str, str]:
    session_id = getattr(request.state, "browser_session_id", None)
    if session_id is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "A browser session is required.",
        )
    try:
        issued = issue_csrf_token(db, session_id=session_id)
        db.commit()
    except BrowserSessionAuthenticationError as error:
        db.rollback()
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Browser session is invalid.",
        ) from error
    except Exception:
        db.rollback()
        raise
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return {"csrf_token": issued.raw_token}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    x_user_id: Annotated[str | None, Header(alias="X-User-ID")] = None,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> None:
    present = require_unambiguous_human_credentials(
        request, settings, x_user_id=x_user_id
    )
    if "browser_session" not in present:
        clear_browser_session_cookie(response, settings=settings)
        return

    raw_token = request.cookies.get(settings.browser_session_cookie_name, "")
    browser_session = get_browser_session_by_token(db, raw_token)
    if (
        browser_session is None
        or db.get(User, browser_session.user_id) is None
        or not browser_session_is_active(browser_session)
    ):
        clear_browser_session_cookie(response, settings=settings)
        return

    csrf_headers = request.headers.getlist("x-csrf-token")
    if len(csrf_headers) != 1 or not csrf_token_matches(
        browser_session, csrf_headers[0]
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "CSRF validation failed.")

    try:
        revoke_browser_session(db, browser_session)
        db.commit()
    except Exception:
        db.rollback()
        raise
    clear_browser_session_cookie(response, settings=settings)
