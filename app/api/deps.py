from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.domain.models import User


@dataclass(frozen=True)
class TenantContext:
    organization_id: UUID
    user_id: UUID


def get_tenant_context(
    organization_id: UUID,
    x_organization_id: Annotated[UUID, Header(alias="X-Organization-ID")],
    x_user_id: Annotated[UUID, Header(alias="X-User-ID")],
    db: Session = Depends(get_db),
) -> TenantContext:
    """Temporary development identity boundary, not a production authentication system."""

    if x_organization_id != organization_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context does not match the requested organization.",
        )

    user = db.scalar(
        select(User).where(
            User.id == x_user_id,
            User.organization_id == organization_id,
        )
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not authorized for the requested organization.",
        )
    return TenantContext(organization_id=organization_id, user_id=user.id)

