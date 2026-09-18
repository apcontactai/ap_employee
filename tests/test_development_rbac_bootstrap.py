import pytest
from sqlalchemy import func, select

from app.cli.bootstrap_development_rbac import bootstrap_development_rbac, main, ROLE_KEY
from app.core.config import Settings
from app.domain.enums import MembershipStatus
from app.domain.models import AuditEvent, MembershipRoleAssignment, OrganizationMembership, Permission, Role, RolePermission
from app.domain.permissions import DEVELOPMENT_OPERATIONAL_PERMISSIONS, PermissionCode


def settings(environment="testing", enabled=True):
    return Settings(_env_file=None, app_environment=environment, development_auth_enabled=enabled,
                    database_url="postgresql+psycopg://localhost/unused")


@pytest.mark.parametrize("environment", ["testing", "development"])
def test_bootstrap_scoped_idempotent_audited_and_excludes_financial_grants(api_context, seeded_tenant, environment):
    with api_context.session_factory() as db:
        arguments = dict(user_id=seeded_tenant.user_one_id, organization_id=seeded_tenant.organization_one_id)
        role_id = bootstrap_development_rbac(db, settings(environment), **arguments)
        db.commit()
        assert bootstrap_development_rbac(db, settings(environment), **arguments) == role_id
        db.commit()
        assert db.scalar(select(func.count()).select_from(Role)) == 1
        assert db.scalar(select(func.count()).select_from(MembershipRoleAssignment)) == 1
        grants = set(db.scalars(select(Permission.code).join(RolePermission).where(RolePermission.role_id == role_id)))
        assert grants == {p.value for p in DEVELOPMENT_OPERATIONAL_PERMISSIONS}
        assert "approval.decide" not in grants and "invoice.complete" not in grants
        role = db.get(Role, role_id)
        assert role.key == ROLE_KEY and role.organization_id == seeded_tenant.organization_one_id
        event = db.scalar(select(AuditEvent))
        assert event.actor_user_id is None
        assert event.event_metadata["target_user_id"] == str(seeded_tenant.user_one_id)
        assert event.entity_id == role_id and event.event_type == "development.rbac_bootstrapped"
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 1
    assert api_context.client.get(f"/api/v1/organizations/{seeded_tenant.organization_one_id}/vendors",
        headers=seeded_tenant.headers_for_one()).status_code == 200
    assert api_context.client.get(f"/api/v1/organizations/{seeded_tenant.organization_two_id}/vendors",
        headers=seeded_tenant.headers_for_two()).status_code == 403


@pytest.mark.parametrize("environment,enabled", [("production", True), ("staging", True), ("testing", False), ("development", False)])
def test_bootstrap_gate(api_context, seeded_tenant, environment, enabled):
    with api_context.session_factory() as db:
        with pytest.raises(ValueError):
            bootstrap_development_rbac(db, settings(environment, enabled),
                user_id=seeded_tenant.user_one_id, organization_id=seeded_tenant.organization_one_id)
        assert db.scalar(select(func.count()).select_from(Role)) == 0


@pytest.mark.parametrize("inactive", [False, True])
def test_bootstrap_requires_active_membership(api_context, seeded_tenant, inactive):
    with api_context.session_factory() as db:
        organization = seeded_tenant.organization_two_id
        if inactive:
            membership = db.scalar(select(OrganizationMembership).where(
                OrganizationMembership.user_id == seeded_tenant.user_one_id))
            membership.status = MembershipStatus.INACTIVE
            organization = seeded_tenant.organization_one_id
            db.commit()
        with pytest.raises(ValueError):
            bootstrap_development_rbac(db, settings(), user_id=seeded_tenant.user_one_id, organization_id=organization)
        assert db.scalar(select(func.count()).select_from(Role)) == 0


def test_bootstrap_rejects_unexpected_existing_role_grants(api_context, seeded_tenant):
    with api_context.session_factory() as db:
        role = Role(organization_id=seeded_tenant.organization_one_id, key=ROLE_KEY, name="Existing")
        db.add(role)
        db.flush()
        approval = db.scalar(select(Permission).where(Permission.code == PermissionCode.APPROVAL_DECIDE))
        db.add(RolePermission(role_id=role.id, permission_id=approval.id))
        db.commit()
        with pytest.raises(ValueError):
            bootstrap_development_rbac(db, settings(), user_id=seeded_tenant.user_one_id,
                                       organization_id=seeded_tenant.organization_one_id)
        assert db.scalar(select(func.count()).select_from(MembershipRoleAssignment)) == 0


def test_bootstrap_cli_requires_explicit_identifiers(monkeypatch):
    monkeypatch.setattr("sys.argv", ["bootstrap"])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
