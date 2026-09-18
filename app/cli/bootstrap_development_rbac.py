"""Run with --user-id UUID --organization-id UUID; grants no approval/completion."""
import argparse
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.config import Settings
from app.domain.enums import MembershipStatus
from app.domain.models import (
    MembershipRoleAssignment, OrganizationMembership, Permission, Role, RolePermission, User,
)
from app.domain.permissions import DEVELOPMENT_OPERATIONAL_PERMISSIONS

ROLE_KEY = "DEVELOPMENT_AP_OPERATOR"


def bootstrap_development_rbac(
    db: Session, settings: Settings, *, user_id: UUID, organization_id: UUID,
) -> UUID:
    """Add explicit local operational grants. Caller commits the transaction."""
    if not settings.development_auth_enabled or settings.app_environment not in {"development", "testing"}:
        raise ValueError("Enabled development/testing authentication is required.")
    membership = db.scalar(select(OrganizationMembership).join(User).where(
        OrganizationMembership.user_id == user_id,
        OrganizationMembership.organization_id == organization_id,
        OrganizationMembership.status == MembershipStatus.ACTIVE,
    ))
    if membership is None:
        raise ValueError("Active human organization membership is required.")
    allowed = {code.value for code in DEVELOPMENT_OPERATIONAL_PERMISSIONS}
    catalog = {permission.code: permission for permission in db.scalars(
        select(Permission).where(Permission.code.in_(allowed))
    )}
    if set(catalog) != allowed:
        raise ValueError("Apply the RBAC catalog migration before bootstrap.")
    role = db.scalar(select(Role).where(Role.organization_id == organization_id, Role.key == ROLE_KEY))
    created_role = role is None
    if role is None:
        role = Role(organization_id=organization_id, key=ROLE_KEY, name="Development AP Operator")
        db.add(role)
        db.flush()
    existing = set(db.scalars(select(Permission.code).join(RolePermission).where(RolePermission.role_id == role.id)))
    if not existing.issubset(allowed):
        raise ValueError("Development role contains unexpected grants; review it manually.")
    added = sorted(allowed - existing)
    for code in added:
        db.add(RolePermission(role_id=role.id, permission_id=catalog[code].id))
    assignment = db.scalar(select(MembershipRoleAssignment).where(
        MembershipRoleAssignment.membership_id == membership.id,
        MembershipRoleAssignment.role_id == role.id,
    ))
    created_assignment = assignment is None
    if assignment is None:
        db.add(MembershipRoleAssignment(organization_id=organization_id,
                                       membership_id=membership.id, role_id=role.id))
    if created_role or added or created_assignment:
        # The target UUID identifies the grantee, not an authenticated CLI
        # operator. Do not falsely attribute this local command to that human.
        record_audit_event(db, organization_id=organization_id, actor_user_id=None,
            event_type="development.rbac_bootstrapped", entity_type="role", entity_id=role.id,
            metadata={"role_created": created_role, "permission_codes_added": added,
                      "membership_id": str(membership.id), "target_user_id": str(user_id),
                      "assignment_created": created_assignment,
                      "mechanism": "explicit_local_command"})
    db.flush()
    return role.id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", type=UUID, required=True)
    parser.add_argument("--organization-id", type=UUID, required=True)
    args = parser.parse_args()
    from app.core.config import get_settings
    settings = get_settings()
    # Refuse before importing/opening the configured DB session in other modes.
    if not settings.development_auth_enabled or settings.app_environment not in {"development", "testing"}:
        parser.error("Enabled development/testing authentication is required.")
    from app.db.session import SessionLocal
    try:
        with SessionLocal.begin() as db:
            bootstrap_development_rbac(db, settings, user_id=args.user_id, organization_id=args.organization_id)
    except Exception:
        # Avoid credential/SQL/connection details in command output.
        parser.exit(1, "Bootstrap failed; no grants were committed. Review configuration and membership.\n")
    print("Development operational role assigned; approval and completion were not granted.")


if __name__ == "__main__":
    main()
