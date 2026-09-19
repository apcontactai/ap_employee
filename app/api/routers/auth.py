from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.identity import (
    HumanPrincipal,
    get_human_principal,
    require_unambiguous_human_credentials,
)
from app.api.session_cookie import clear_browser_session_cookie
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.domain.models import User
from app.services.browser_session import (
    BrowserSessionAuthenticationError,
    browser_session_is_active,
    csrf_token_matches,
    get_browser_session_by_token,
    issue_csrf_token,
    revoke_browser_session,
)


router = APIRouter(prefix="/auth", tags=["authentication"])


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
