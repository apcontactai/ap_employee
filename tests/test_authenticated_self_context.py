from __future__ import annotations

from time import time

from sqlalchemy import select

import app.api.identity as identity_module
from app.core.config import Settings, get_settings
from app.domain.enums import MembershipStatus
from app.domain.models import ExternalHumanIdentity, OrganizationMembership
from app.domain.permissions import PermissionCode
from app.main import app
from app.security.oidc import VerifiedOidcIdentity


ISSUER = "https://issuer.example.test"


class StaticVerifiedOidcToken:
    def __init__(self, subject: str) -> None:
        self.subject = subject

    def verify(self, _: str) -> VerifiedOidcIdentity:
        return VerifiedOidcIdentity(
            issuer=ISSUER,
            subject=self.subject,
            expires_at=int(time()) + 300,
        )


def use_oidc(api_context, monkeypatch, *, subject: str) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        app_environment="testing",
        database_url="sqlite+pysqlite://",
        development_auth_enabled=False,
        oidc_issuer=ISSUER,
        oidc_audience="ap-api",
    )
    verifier = StaticVerifiedOidcToken(subject)
    monkeypatch.setattr(identity_module, "get_oidc_token_verifier", lambda _: verifier)


def dev_headers(user_id) -> dict[str, str]:
    return {"X-User-ID": str(user_id)}


def test_bound_oidc_user_receives_only_local_self_identity(
    api_context, seeded_tenant, monkeypatch,
):
    with api_context.session_factory.begin() as db:
        db.add(ExternalHumanIdentity(
            user_id=seeded_tenant.user_one_id,
            issuer=ISSUER,
            subject="human-one",
        ))
        membership_id = db.scalar(select(OrganizationMembership.id).where(
            OrganizationMembership.user_id == seeded_tenant.user_one_id,
            OrganizationMembership.organization_id == seeded_tenant.organization_one_id,
        ))
    use_oidc(api_context, monkeypatch, subject="human-one")

    response = api_context.client.get(
        "/api/v1/me", headers={"Authorization": "Bearer test-token"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "user_id": str(seeded_tenant.user_one_id),
        "display_name": "One",
        "memberships": [{
            "membership_id": str(membership_id),
            "organization_id": str(seeded_tenant.organization_one_id),
            "organization_name": "Organization One",
            "status": "ACTIVE",
            "permissions": [],
            "legal_entities": [],
        }],
    }
    assert "subject" not in response.text
    assert "token" not in response.text


def test_only_active_memberships_are_returned(api_context, seeded_tenant):
    with api_context.session_factory.begin() as db:
        membership = db.scalar(select(OrganizationMembership).where(
            OrganizationMembership.user_id == seeded_tenant.user_one_id,
            OrganizationMembership.organization_id == seeded_tenant.organization_one_id,
        ))
        membership.status = MembershipStatus.INACTIVE
        db.add(OrganizationMembership(
            user_id=seeded_tenant.user_one_id,
            organization_id=seeded_tenant.organization_two_id,
            status=MembershipStatus.ACTIVE,
        ))

    response = api_context.client.get(
        "/api/v1/me", headers=dev_headers(seeded_tenant.user_one_id),
    )
    assert response.status_code == 200
    memberships = response.json()["memberships"]
    assert [item["organization_id"] for item in memberships] == [
        str(seeded_tenant.organization_two_id)
    ]
    assert all(item["status"] == "ACTIVE" for item in memberships)


def test_user_with_zero_active_memberships_receives_empty_context(
    api_context, seeded_tenant,
):
    with api_context.session_factory.begin() as db:
        membership = db.scalar(select(OrganizationMembership).where(
            OrganizationMembership.user_id == seeded_tenant.user_one_id,
        ))
        membership.status = MembershipStatus.INACTIVE

    response = api_context.client.get(
        "/api/v1/me", headers=dev_headers(seeded_tenant.user_one_id),
    )
    assert response.status_code == 200
    assert response.json()["memberships"] == []


def test_permissions_come_from_roles_are_sorted_and_deduplicated(
    api_context, seeded_tenant, grant_permissions,
):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
                      PermissionCode.VENDOR_READ)
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
                      PermissionCode.VENDOR_READ)
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
                      PermissionCode.INVOICE_READ)

    response = api_context.client.get(
        "/api/v1/me", headers=dev_headers(seeded_tenant.user_one_id),
    )
    assert response.status_code == 200
    assert response.json()["memberships"][0]["permissions"] == [
        "invoice.read", "vendor.read"
    ]


def test_membership_without_roles_needs_no_business_permission_for_me(
    api_context, seeded_tenant,
):
    response = api_context.client.get(
        "/api/v1/me", headers=dev_headers(seeded_tenant.user_one_id),
    )
    assert response.status_code == 200
    assert response.json()["memberships"][0]["permissions"] == []


def test_permissions_are_membership_and_organization_scoped(
    api_context, seeded_tenant, grant_permissions,
):
    with api_context.session_factory.begin() as db:
        db.add(OrganizationMembership(
            user_id=seeded_tenant.user_one_id,
            organization_id=seeded_tenant.organization_two_id,
            status=MembershipStatus.ACTIVE,
        ))
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
                      PermissionCode.VENDOR_READ)
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_two_id,
                      PermissionCode.INVOICE_READ)
    grant_permissions(seeded_tenant.user_two_id, seeded_tenant.organization_two_id,
                      PermissionCode.INVOICE_COMPLETE)

    response = api_context.client.get(
        "/api/v1/me", headers=dev_headers(seeded_tenant.user_one_id),
    )
    assert response.status_code == 200
    by_organization = {
        item["organization_id"]: item["permissions"]
        for item in response.json()["memberships"]
    }
    assert by_organization == {
        str(seeded_tenant.organization_one_id): ["vendor.read"],
        str(seeded_tenant.organization_two_id): ["invoice.read"],
    }


def test_legacy_user_organization_alone_does_not_create_me_membership(
    api_context, seeded_tenant,
):
    with api_context.session_factory.begin() as db:
        membership = db.scalar(select(OrganizationMembership).where(
            OrganizationMembership.user_id == seeded_tenant.user_one_id,
        ))
        db.delete(membership)

    response = api_context.client.get(
        "/api/v1/me", headers=dev_headers(seeded_tenant.user_one_id),
    )
    assert response.status_code == 200
    assert response.json()["memberships"] == []


def test_me_without_authentication_keeps_current_401_semantics(api_context):
    response = api_context.client.get("/api/v1/me")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_valid_but_unbound_oidc_identity_remains_forbidden(
    api_context, seeded_tenant, monkeypatch,
):
    use_oidc(api_context, monkeypatch, subject="unbound-human")
    response = api_context.client.get(
        "/api/v1/me", headers={"Authorization": "Bearer test-token"},
    )
    assert response.status_code == 403


def test_development_adapter_remains_explicitly_gated(
    api_context, seeded_tenant,
):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        app_environment="testing",
        database_url="sqlite+pysqlite://",
        development_auth_enabled=False,
    )
    response = api_context.client.get(
        "/api/v1/me", headers=dev_headers(seeded_tenant.user_one_id),
    )
    assert response.status_code == 400
