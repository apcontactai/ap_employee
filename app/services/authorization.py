"""Human organization RBAC. Authentication occurs before this service."""
from dataclasses import dataclass
from collections.abc import Iterable
from enum import Enum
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


class AuthorizationDenialReason(str, Enum):
    HUMAN_TENANT_CONTEXT_REQUIRED = "human_tenant_context_required"
    ACTIVE_MEMBERSHIP_REQUIRED = "active_membership_required"
    INACTIVE_MEMBERSHIP = "inactive_membership"
    INVALID_AUTHORIZATION_REQUIREMENT = "invalid_authorization_requirement"
    REQUIRED_PERMISSION_NOT_GRANTED = "required_permission_not_granted"
    ACTIVE_LEGAL_ENTITY_SCOPE_REQUIRED = "active_legal_entity_scope_required"


class AuthorizationDeniedError(Exception):
    def __init__(self, reason: AuthorizationDenialReason) -> None:
        self.reason = reason
        super().__init__(reason.value)


def _permission_value(permission: str | PermissionCode) -> str:
    return permission.value if isinstance(permission, PermissionCode) else permission


def require_permissions(db: Session, tenant: TenantContext, required: Iterable[str]) -> None:
    """Revalidate active human membership, then require every explicit grant."""
    if not isinstance(tenant, TenantContext):
        raise AuthorizationDeniedError(
            AuthorizationDenialReason.HUMAN_TENANT_CONTEXT_REQUIRED
        )
    membership = db.scalar(select(OrganizationMembership).join(User).where(
        OrganizationMembership.user_id == tenant.user_id,
        OrganizationMembership.organization_id == tenant.organization_id,
        OrganizationMembership.status == MembershipStatus.ACTIVE,
    ))
    if membership is None:
        raise AuthorizationDeniedError(
            AuthorizationDenialReason.ACTIVE_MEMBERSHIP_REQUIRED
        )
    requested = {_permission_value(permission) for permission in required}
    if not requested or not requested.issubset({code.value for code in PermissionCode}):
        raise AuthorizationDeniedError(
            AuthorizationDenialReason.INVALID_AUTHORIZATION_REQUIREMENT
        )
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
        raise AuthorizationDeniedError(
            AuthorizationDenialReason.REQUIRED_PERMISSION_NOT_GRANTED
        )


def require_legal_entity_scope(
    db: Session,
    tenant: TenantContext,
    legal_entity_id: UUID,
) -> None:
    """Require an explicit active membership-to-active-entity scope assignment."""

    if not isinstance(tenant, TenantContext) or not isinstance(legal_entity_id, UUID):
        raise AuthorizationDeniedError(
            AuthorizationDenialReason.HUMAN_TENANT_CONTEXT_REQUIRED
        )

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
        raise AuthorizationDeniedError(
            AuthorizationDenialReason.ACTIVE_LEGAL_ENTITY_SCOPE_REQUIRED
        )


def require_legal_entity_permissions(
    db: Session,
    tenant: TenantContext,
    legal_entity_id: UUID,
    required: Iterable[str],
) -> None:
    """Require both organization RBAC and explicit legal-entity scope."""

    require_permissions(db, tenant, required)
    require_legal_entity_scope(db, tenant, legal_entity_id)
