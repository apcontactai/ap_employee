"""Human organization RBAC. Authentication occurs before this service."""
from dataclasses import dataclass
from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import MembershipStatus
from app.domain.models import (
    MembershipRoleAssignment, OrganizationMembership, Permission, Role, RolePermission, User,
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
