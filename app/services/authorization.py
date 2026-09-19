"""Human organization RBAC. Authentication occurs before this service."""
from dataclasses import dataclass
from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import LegalEntityStatus, MembershipStatus
from app.domain.models import (
    LegalEntity,
    MembershipLegalEntityScope,
    MembershipRoleAssignment,
    OrganizationMembership,
    Permission,
    Role,
    RolePermission,
    User,
)
from app.domain.permissions import PermissionCode


@dataclass(frozen=True)
class TenantContext:
    organization_id: UUID
    user_id: UUID


class AuthorizationDeniedError(Exception):
    pass


def require_permissions(db: Session, tenant: TenantContext, required: Iterable[str]) -> None:
    """Revalidate active human membership, then require every explicit grant."""
    if not isinstance(tenant, TenantContext):
        raise AuthorizationDeniedError("Human organization authority is required.")
    membership = db.scalar(select(OrganizationMembership).join(User).where(
        OrganizationMembership.user_id == tenant.user_id,
        OrganizationMembership.organization_id == tenant.organization_id,
        OrganizationMembership.status == MembershipStatus.ACTIVE,
    ))
    if membership is None:
        raise AuthorizationDeniedError("Active organization membership is required.")
    requested = set(required)
    if not requested or not requested.issubset({code.value for code in PermissionCode}):
        raise AuthorizationDeniedError("Permission is not available.")
    granted = set(db.scalars(select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(Role, Role.id == RolePermission.role_id)
        .join(MembershipRoleAssignment, MembershipRoleAssignment.role_id == Role.id)
        .where(
            MembershipRoleAssignment.membership_id == membership.id,
            MembershipRoleAssignment.organization_id == tenant.organization_id,
            Role.organization_id == tenant.organization_id,
            Permission.code.in_(requested),
        )))
    if not requested.issubset(granted):
        raise AuthorizationDeniedError("Required permission is not granted.")


def require_legal_entity_scope(
    db: Session,
    tenant: TenantContext,
    legal_entity_id: UUID,
) -> None:
    """Require an explicit active membership-to-active-entity scope assignment."""

    if not isinstance(tenant, TenantContext) or not isinstance(legal_entity_id, UUID):
        raise AuthorizationDeniedError("Human legal-entity authority is required.")

    scoped_entity = db.scalar(
        select(LegalEntity.id)
        .join(
            MembershipLegalEntityScope,
            (MembershipLegalEntityScope.legal_entity_id == LegalEntity.id)
            & (MembershipLegalEntityScope.organization_id == LegalEntity.organization_id),
        )
        .join(
            OrganizationMembership,
            (OrganizationMembership.id == MembershipLegalEntityScope.membership_id)
            & (
                OrganizationMembership.organization_id
                == MembershipLegalEntityScope.organization_id
            ),
        )
        .where(
            LegalEntity.id == legal_entity_id,
            LegalEntity.organization_id == tenant.organization_id,
            LegalEntity.status == LegalEntityStatus.ACTIVE,
            MembershipLegalEntityScope.organization_id == tenant.organization_id,
            OrganizationMembership.user_id == tenant.user_id,
            OrganizationMembership.organization_id == tenant.organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
        )
    )
    if scoped_entity is None:
        raise AuthorizationDeniedError("Active legal-entity scope is required.")


def require_legal_entity_permissions(
    db: Session,
    tenant: TenantContext,
    legal_entity_id: UUID,
    required: Iterable[str],
) -> None:
    """Require both organization RBAC and explicit legal-entity scope."""

    require_permissions(db, tenant, required)
    require_legal_entity_scope(db, tenant, legal_entity_id)
