from time import time
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

import app.api.identity as identity_module
from app.core.config import Settings, get_settings
from app.domain.enums import LegalEntityStatus, MembershipStatus, RegistrationStatus
from app.domain.models import (
    ExternalHumanIdentity,
    LegalEntity,
    MembershipLegalEntityScope,
    OrganizationMembership,
    Registration,
)
from app.domain.permissions import PermissionCode as P
from app.main import app
from app.security.oidc import VerifiedOidcIdentity
from app.services.authorization import (
    AuthorizationDeniedError,
    TenantContext,
    require_legal_entity_permissions,
    require_legal_entity_scope,
    require_permissions,
)


def add_legal_entity(db, organization_id, name="Entity", status=LegalEntityStatus.ACTIVE):
    legal_entity = LegalEntity(
        organization_id=organization_id,
        name=f"{name}-{uuid4()}",
        status=status,
    )
    db.add(legal_entity)
    db.flush()
    return legal_entity


def add_scope(db, user_id, organization_id, legal_entity_id):
    membership = db.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.organization_id == organization_id,
        )
    )
    assert membership is not None
    scope = MembershipLegalEntityScope(
        organization_id=organization_id,
        membership_id=membership.id,
        legal_entity_id=legal_entity_id,
    )
    db.add(scope)
    db.flush()
    return scope


def context(seeded_tenant):
    return TenantContext(
        seeded_tenant.organization_one_id,
        seeded_tenant.user_one_id,
    )


def test_active_membership_with_explicit_scope_satisfies_entity_scope(
    api_context, seeded_tenant,
):
    with api_context.session_factory.begin() as db:
        legal_entity = add_legal_entity(db, seeded_tenant.organization_one_id)
        add_scope(
            db,
            seeded_tenant.user_one_id,
            seeded_tenant.organization_one_id,
            legal_entity.id,
        )
        legal_entity_id = legal_entity.id
    with api_context.session_factory() as db:
        require_legal_entity_scope(db, context(seeded_tenant), legal_entity_id)


def test_membership_alone_and_unknown_entity_default_deny(api_context, seeded_tenant):
    with api_context.session_factory.begin() as db:
        legal_entity_id = add_legal_entity(
            db, seeded_tenant.organization_one_id
        ).id
    with api_context.session_factory() as db:
        with pytest.raises(AuthorizationDeniedError):
            require_legal_entity_scope(db, context(seeded_tenant), legal_entity_id)
        with pytest.raises(AuthorizationDeniedError):
            require_legal_entity_scope(db, context(seeded_tenant), uuid4())


def test_permission_without_scope_is_insufficient(
    api_context, seeded_tenant, grant_permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        P.INVOICE_READ,
    )
    with api_context.session_factory.begin() as db:
        legal_entity_id = add_legal_entity(
            db, seeded_tenant.organization_one_id
        ).id
    with api_context.session_factory() as db:
        require_permissions(db, context(seeded_tenant), [P.INVOICE_READ])
        with pytest.raises(AuthorizationDeniedError):
            require_legal_entity_permissions(
                db, context(seeded_tenant), legal_entity_id, [P.INVOICE_READ]
            )


def test_scope_without_permission_is_insufficient(api_context, seeded_tenant):
    with api_context.session_factory.begin() as db:
        legal_entity = add_legal_entity(db, seeded_tenant.organization_one_id)
        add_scope(
            db,
            seeded_tenant.user_one_id,
            seeded_tenant.organization_one_id,
            legal_entity.id,
        )
        legal_entity_id = legal_entity.id
    with api_context.session_factory() as db:
        require_legal_entity_scope(db, context(seeded_tenant), legal_entity_id)
        with pytest.raises(AuthorizationDeniedError):
            require_legal_entity_permissions(
                db, context(seeded_tenant), legal_entity_id, [P.INVOICE_READ]
            )


def test_permission_and_scope_are_both_sufficient(
    api_context, seeded_tenant, grant_permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        P.INVOICE_READ,
    )
    with api_context.session_factory.begin() as db:
        legal_entity = add_legal_entity(db, seeded_tenant.organization_one_id)
        add_scope(
            db,
            seeded_tenant.user_one_id,
            seeded_tenant.organization_one_id,
            legal_entity.id,
        )
        legal_entity_id = legal_entity.id
    with api_context.session_factory() as db:
        require_legal_entity_permissions(
            db, context(seeded_tenant), legal_entity_id, [P.INVOICE_READ]
        )


def test_inactive_membership_and_inactive_entity_deny(api_context, seeded_tenant):
    with api_context.session_factory.begin() as db:
        active_entity = add_legal_entity(db, seeded_tenant.organization_one_id)
        inactive_entity = add_legal_entity(
            db,
            seeded_tenant.organization_one_id,
            name="Inactive",
            status=LegalEntityStatus.INACTIVE,
        )
        add_scope(
            db,
            seeded_tenant.user_one_id,
            seeded_tenant.organization_one_id,
            active_entity.id,
        )
        add_scope(
            db,
            seeded_tenant.user_one_id,
            seeded_tenant.organization_one_id,
            inactive_entity.id,
        )
        active_entity_id = active_entity.id
        inactive_entity_id = inactive_entity.id
    with api_context.session_factory() as db:
        with pytest.raises(AuthorizationDeniedError):
            require_legal_entity_scope(db, context(seeded_tenant), inactive_entity_id)
        membership = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.user_id == seeded_tenant.user_one_id,
                OrganizationMembership.organization_id
                == seeded_tenant.organization_one_id,
            )
        )
        membership.status = MembershipStatus.INACTIVE
        db.commit()
        with pytest.raises(AuthorizationDeniedError):
            require_legal_entity_scope(db, context(seeded_tenant), active_entity_id)


def test_cross_organization_entity_denied(api_context, seeded_tenant):
    with api_context.session_factory.begin() as db:
        other_entity_id = add_legal_entity(
            db, seeded_tenant.organization_two_id, name="Other"
        ).id
    with api_context.session_factory() as db:
        with pytest.raises(AuthorizationDeniedError):
            require_legal_entity_scope(db, context(seeded_tenant), other_entity_id)


def test_database_rejects_cross_organization_scope(api_context, seeded_tenant):
    with api_context.session_factory() as db:
        membership = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.user_id == seeded_tenant.user_one_id
            )
        )
        other_entity = add_legal_entity(db, seeded_tenant.organization_two_id)
        db.add(
            MembershipLegalEntityScope(
                organization_id=seeded_tenant.organization_one_id,
                membership_id=membership.id,
                legal_entity_id=other_entity.id,
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


def test_database_rejects_cross_organization_registration(
    api_context, seeded_tenant,
):
    with api_context.session_factory() as db:
        other_entity = add_legal_entity(db, seeded_tenant.organization_two_id)
        db.add(
            Registration(
                organization_id=seeded_tenant.organization_one_id,
                legal_entity_id=other_entity.id,
                registration_type="TAX",
                identifier="sensitive-not-logged",
                jurisdiction_code="IN",
                status=RegistrationStatus.ACTIVE,
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


def test_legacy_user_organization_is_not_scope_authority(api_context, seeded_tenant):
    with api_context.session_factory.begin() as db:
        membership = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.user_id == seeded_tenant.user_one_id,
                OrganizationMembership.organization_id
                == seeded_tenant.organization_one_id,
            )
        )
        db.delete(membership)
        legal_entity_id = add_legal_entity(
            db, seeded_tenant.organization_one_id
        ).id
    with api_context.session_factory() as db:
        with pytest.raises(AuthorizationDeniedError):
            require_legal_entity_scope(db, context(seeded_tenant), legal_entity_id)


def test_provider_identity_and_claim_headers_do_not_create_scope(
    api_context, seeded_tenant, monkeypatch,
):
    issuer = "https://issuer.example.test"

    class VerifiedToken:
        def verify(self, _: str) -> VerifiedOidcIdentity:
            return VerifiedOidcIdentity(
                issuer=issuer,
                subject="scopeless-human",
                expires_at=int(time()) + 300,
            )

    with api_context.session_factory.begin() as db:
        db.add(
            ExternalHumanIdentity(
                user_id=seeded_tenant.user_one_id,
                issuer=issuer,
                subject="scopeless-human",
            )
        )
        add_legal_entity(db, seeded_tenant.organization_one_id)
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        app_environment="testing",
        database_url="sqlite+pysqlite://",
        development_auth_enabled=False,
        oidc_issuer=issuer,
        oidc_audience="ap-api",
    )
    monkeypatch.setattr(identity_module, "get_oidc_token_verifier", lambda _: VerifiedToken())

    response = api_context.client.get(
        "/api/v1/me",
        headers={
            "Authorization": "Bearer opaque-test-token",
            "X-Roles": "ORG_ADMIN",
            "X-Legal-Entity-Scope": "*",
        },
    )
    assert response.status_code == 200
    assert response.json()["memberships"][0]["legal_entities"] == []


def test_me_returns_only_active_explicit_scopes(api_context, seeded_tenant):
    with api_context.session_factory.begin() as db:
        second = add_legal_entity(db, seeded_tenant.organization_one_id, name="Zulu")
        first = add_legal_entity(db, seeded_tenant.organization_one_id, name="Alpha")
        inactive = add_legal_entity(
            db,
            seeded_tenant.organization_one_id,
            name="Hidden",
            status=LegalEntityStatus.INACTIVE,
        )
        for legal_entity in (second, first, inactive):
            add_scope(
                db,
                seeded_tenant.user_one_id,
                seeded_tenant.organization_one_id,
                legal_entity.id,
            )
        first_id, second_id = first.id, second.id

    response = api_context.client.get(
        "/api/v1/me", headers={"X-User-ID": str(seeded_tenant.user_one_id)}
    )
    assert response.status_code == 200
    legal_entities = response.json()["memberships"][0]["legal_entities"]
    assert [entity["legal_entity_id"] for entity in legal_entities] == [
        str(first_id),
        str(second_id),
    ]
    assert [entity["name"].split("-")[0] for entity in legal_entities] == [
        "Alpha",
        "Zulu",
    ]
    assert [entity["status"] for entity in legal_entities] == ["ACTIVE", "ACTIVE"]


def test_existing_organization_rbac_does_not_require_entity_scope(
    api_context, seeded_tenant, grant_permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        P.VENDOR_READ,
    )
    response = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/vendors",
        headers=seeded_tenant.headers_for_one(),
    )
    assert response.status_code == 200
