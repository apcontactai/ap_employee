from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.api.identity import HumanPrincipal, get_human_principal
from app.domain.enums import MembershipStatus
from app.domain.models import OrganizationMembership


@dataclass(frozen=True)
class TenantContext:
    organization_id: UUID
    user_id: UUID


def get_tenant_context(
    organization_id: UUID,
    x_organization_id: Annotated[UUID, Header(alias="X-Organization-ID")],
    principal: Annotated[HumanPrincipal, Depends(get_human_principal)],
    db: Session = Depends(get_db),
) -> TenantContext:
    """Resolve active membership; this context grants no financial authority."""

    if x_organization_id != organization_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context does not match the requested organization.",
        )

    membership = db.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.user_id == principal.user_id,
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
        )
    )
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not authorized for the requested organization.",
        )
    return TenantContext(organization_id=organization_id, user_id=principal.user_id)
