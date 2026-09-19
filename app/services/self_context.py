from __future__ import annotations

from collections import defaultdict
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import LegalEntityStatus, MembershipStatus
from app.domain.models import (
    LegalEntity,
    MembershipLegalEntityScope,
    MembershipRoleAssignment,
    Organization,
    OrganizationMembership,
    Permission,
    Role,
    RolePermission,
    User,
)
from app.schemas.identity import SelfContext, SelfLegalEntity, SelfOrganizationMembership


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
    legal_entities_by_membership: dict[UUID, list[SelfLegalEntity]] = defaultdict(list)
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

        legal_entity_rows = db.execute(
            select(
                MembershipLegalEntityScope.membership_id,
                MembershipLegalEntityScope.organization_id,
                LegalEntity,
            )
            .join(
                LegalEntity,
                (LegalEntity.id == MembershipLegalEntityScope.legal_entity_id)
                & (
                    LegalEntity.organization_id
                    == MembershipLegalEntityScope.organization_id
                ),
            )
            .where(
                MembershipLegalEntityScope.membership_id.in_(
                    tuple(organization_by_membership)
                ),
                LegalEntity.status == LegalEntityStatus.ACTIVE,
            )
            .order_by(
                MembershipLegalEntityScope.membership_id,
                LegalEntity.name,
                LegalEntity.id,
            )
        )
        for membership_id, organization_id, legal_entity in legal_entity_rows:
            if organization_by_membership.get(membership_id) == organization_id:
                legal_entities_by_membership[membership_id].append(
                    SelfLegalEntity(
                        legal_entity_id=legal_entity.id,
                        name=legal_entity.name,
                        status=legal_entity.status,
                    )
                )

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
                legal_entities=legal_entities_by_membership[membership.id],
            )
            for membership, organization in membership_rows
        ],
    )
