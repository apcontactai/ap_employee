from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.domain.models import ExternalHumanIdentity, User
from app.services.browser_session import (
    BrowserSessionAuthenticationError,
    authenticate_browser_session,
    csrf_token_matches,
)
from app.security.oidc import (
    InvalidAccessToken,
    OidcProviderUnavailable,
    OidcTokenVerifier,
    OidcVerifierConfiguration,
)


@dataclass(frozen=True)
class HumanPrincipal:
    """Resolved human identity only; carries no roles or financial authority."""

    user_id: UUID


_bearer = HTTPBearer(auto_error=False)


def _authentication_required() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Authentication is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _invalid_bearer() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Bearer authentication is invalid.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _invalid_browser_session() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Browser session is invalid.",
    )


def _ambiguous_credentials() -> HTTPException:
    return HTTPException(
        status.HTTP_400_BAD_REQUEST,
        "Multiple human authentication mechanisms cannot be combined.",
    )


def present_human_credentials(
    request: Request, settings: Settings, *, x_user_id: str | None,
) -> set[str]:
    present: set[str] = set()
    if settings.browser_session_cookie_name in request.cookies:
        present.add("browser_session")
    if "authorization" in request.headers:
        present.add("authorization")
    if x_user_id is not None:
        present.add("development_header")
    return present


def require_unambiguous_human_credentials(
    request: Request, settings: Settings, *, x_user_id: str | None,
) -> set[str]:
    # Scalar Header/HTTPBearer parsing selects one value. Inspect the original
    # ASGI fields before trusting identity or organization context instead.
    seen: set[bytes] = set()
    for name, _ in request.scope["headers"]:
        name = name.lower()
        if name not in {b"authorization", b"x-user-id", b"x-organization-id"}:
            continue
        if name in seen:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "Request headers are ambiguous."
            )
        seen.add(name)

    present = present_human_credentials(request, settings, x_user_id=x_user_id)
    if len(present) > 1:
        raise _ambiguous_credentials()
    return present


@lru_cache(maxsize=16)
def _cached_oidc_verifier(
    issuer: str,
    audience: str,
    discovery_url: str,
    algorithms: tuple[str, ...],
    clock_skew_seconds: int,
    http_timeout_seconds: float,
    jwks_cache_seconds: int,
    require_https: bool,
) -> OidcTokenVerifier:
    return OidcTokenVerifier(OidcVerifierConfiguration(
        issuer=issuer,
        audience=audience,
        discovery_url=discovery_url,
        allowed_algorithms=algorithms,
        clock_skew_seconds=clock_skew_seconds,
        http_timeout_seconds=http_timeout_seconds,
        jwks_cache_seconds=jwks_cache_seconds,
        require_https=require_https,
    ))


def get_oidc_token_verifier(settings: Settings) -> OidcTokenVerifier:
    if not settings.oidc_issuer or not settings.oidc_audience:
        raise OidcProviderUnavailable("OIDC authentication is not configured.")
    discovery_url = settings.oidc_discovery_url or (
        settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration"
    )
    return _cached_oidc_verifier(
        settings.oidc_issuer,
        settings.oidc_audience,
        discovery_url,
        settings.oidc_algorithm_allowlist,
        settings.oidc_clock_skew_seconds,
        settings.oidc_http_timeout_seconds,
        settings.oidc_jwks_cache_seconds,
        settings.app_environment not in {"development", "testing"},
    )


def get_development_human_principal(
    *, x_user_id: str | None, db: Session,
) -> HumanPrincipal:
    try:
        user_id = UUID(x_user_id) if x_user_id is not None else None
    except ValueError:
        user_id = None
    if user_id is None or db.get(User, user_id) is None:
        raise _authentication_required()
    return HumanPrincipal(user_id=user_id)


def get_oidc_human_principal(
    *, credentials: HTTPAuthorizationCredentials | None, settings: Settings, db: Session,
) -> HumanPrincipal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _authentication_required()
    try:
        verified = get_oidc_token_verifier(settings).verify(credentials.credentials)
    except InvalidAccessToken as error:
        raise _invalid_bearer() from error
    except OidcProviderUnavailable as error:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Authentication service is temporarily unavailable.",
        ) from error

    user = db.scalar(
        select(User)
        .join(ExternalHumanIdentity, ExternalHumanIdentity.user_id == User.id)
        .where(
            ExternalHumanIdentity.issuer == verified.issuer,
            ExternalHumanIdentity.subject == verified.subject,
        )
    )
    if user is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Authenticated identity is not authorized for this application.",
        )
    return HumanPrincipal(user_id=user.id)


def get_human_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    x_user_id: Annotated[str | None, Header(alias="X-User-ID")] = None,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> HumanPrincipal:
    present_credentials = require_unambiguous_human_credentials(
        request, settings, x_user_id=x_user_id
    )

    if "browser_session" in present_credentials:
        try:
            browser_session = authenticate_browser_session(
                db, request.cookies.get(settings.browser_session_cookie_name, "")
            )
        except BrowserSessionAuthenticationError as error:
            raise _invalid_browser_session() from error

        if request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            csrf_headers = request.headers.getlist("x-csrf-token")
            if len(csrf_headers) != 1 or not csrf_token_matches(
                browser_session, csrf_headers[0]
            ):
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN,
                    "CSRF validation failed.",
                )

        request.state.browser_session_id = browser_session.id
        return HumanPrincipal(user_id=browser_session.user_id)

    development_mode = settings.app_environment in {"development", "testing"}
    if development_mode and settings.development_auth_enabled:
        if credentials is not None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "Development and bearer authentication cannot be combined.",
            )
        return get_development_human_principal(x_user_id=x_user_id, db=db)

    if x_user_id is not None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Development identity headers are not accepted.",
        )
    return get_oidc_human_principal(credentials=credentials, settings=settings, db=db)
