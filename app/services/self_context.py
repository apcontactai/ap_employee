from __future__ import annotations

from collections import defaultdict
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import MembershipStatus
from app.domain.models import (
    MembershipRoleAssignment,
    Organization,
    OrganizationMembership,
    Permission,
    Role,
    RolePermission,
    User,
)
from app.schemas.identity import SelfContext, SelfOrganizationMembership


class LocalHumanIdentityUnavailableError(Exception):
    pass


def get_self_context(db: Session, *, user_id: UUID) -> SelfContext:
    """Build the authenticated human's local membership and RBAC read model."""

    user = db.get(User, user_id)
    if user is None:
        raise LocalHumanIdentityUnavailableError("Local human identity is unavailable.")

    membership_rows = db.execute(
        select(OrganizationMembership, Organization)
        .join(Organization, Organization.id == OrganizationMembership.organization_id)
        .where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
        )
        .order_by(Organization.name, Organization.id, OrganizationMembership.id)
    ).all()

    organization_by_membership = {
        membership.id: membership.organization_id
        for membership, _ in membership_rows
    }
    permissions_by_membership: dict[UUID, set[str]] = defaultdict(set)
    if organization_by_membership:
        permission_rows = db.execute(
            select(
                MembershipRoleAssignment.membership_id,
                MembershipRoleAssignment.organization_id,
                Permission.code,
            )
            .join(Role, Role.id == MembershipRoleAssignment.role_id)
            .join(RolePermission, RolePermission.role_id == Role.id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(
                MembershipRoleAssignment.membership_id.in_(tuple(organization_by_membership)),
                MembershipRoleAssignment.organization_id == Role.organization_id,
            )
        )
        for membership_id, organization_id, permission_code in permission_rows:
            if organization_by_membership.get(membership_id) == organization_id:
                permissions_by_membership[membership_id].add(permission_code)

    return SelfContext(
        user_id=user.id,
        display_name=user.display_name,
        memberships=[
            SelfOrganizationMembership(
                membership_id=membership.id,
                organization_id=organization.id,
                organization_name=organization.name,
                status=membership.status,
                permissions=sorted(permissions_by_membership[membership.id]),
            )
            for membership, organization in membership_rows
        ],
    )
