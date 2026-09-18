from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.domain.models import User


@dataclass(frozen=True)
class HumanPrincipal:
    """Resolved human identity only; carries no roles or financial authority."""

    user_id: UUID


def get_human_principal(
    x_user_id: Annotated[str | None, Header(alias="X-User-ID")] = None,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> HumanPrincipal:
    """Explicit dev adapter. No production authenticator exists in this slice."""
    if (
        not settings.development_auth_enabled
        or settings.app_environment not in {"development", "testing"}
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication is required.")
    try:
        user_id = UUID(x_user_id) if x_user_id is not None else None
    except ValueError:
        user_id = None
    if user_id is None or db.get(User, user_id) is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid human identity.")
    return HumanPrincipal(user_id=user_id)
