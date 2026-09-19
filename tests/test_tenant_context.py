from uuid import uuid4

import pytest

import app.api.deps as deps_module
from app.db.session import (
    TenantContextBindingError,
    establish_validated_tenant_context,
    validated_tenant_context,
)
from app.domain.permissions import PermissionCode as P


def vendors_url(organization_id):
    return f"/api/v1/organizations/{organization_id}/vendors"


def test_validated_session_tenant_cannot_be_replaced(api_context, seeded_tenant):
    with api_context.session_factory() as db:
        establish_validated_tenant_context(db, seeded_tenant.organization_one_id)
        assert validated_tenant_context(db) == seeded_tenant.organization_one_id
        establish_validated_tenant_context(db, seeded_tenant.organization_one_id)
        with pytest.raises(TenantContextBindingError):
            establish_validated_tenant_context(db, seeded_tenant.organization_two_id)
        with pytest.raises(TenantContextBindingError):
            establish_validated_tenant_context(db, str(uuid4()))  # type: ignore[arg-type]


def test_only_active_server_membership_reaches_db_tenant_binding(
    api_context, seeded_tenant, grant_permissions, monkeypatch,
):
    calls = []
    original = deps_module.establish_validated_tenant_context

    def recording_bind(db, organization_id):
        calls.append(organization_id)
        original(db, organization_id)

    monkeypatch.setattr(
        deps_module, "establish_validated_tenant_context", recording_bind
    )
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        P.VENDOR_READ,
    )

    mismatch = api_context.client.get(
        vendors_url(seeded_tenant.organization_one_id),
        headers={
            "X-User-ID": str(seeded_tenant.user_one_id),
            "X-Organization-ID": str(seeded_tenant.organization_two_id),
        },
    )
    assert mismatch.status_code == 403
    assert calls == []

    no_membership = api_context.client.get(
        vendors_url(seeded_tenant.organization_two_id),
        headers={
            "X-User-ID": str(seeded_tenant.user_one_id),
            "X-Organization-ID": str(seeded_tenant.organization_two_id),
        },
    )
    assert no_membership.status_code == 403
    assert calls == []

    allowed = api_context.client.get(
        vendors_url(seeded_tenant.organization_one_id),
        headers=seeded_tenant.headers_for_one(),
    )
    assert allowed.status_code == 200
    assert calls == [seeded_tenant.organization_one_id]


def test_self_context_bootstrap_does_not_establish_business_tenant(
    api_context, seeded_tenant, monkeypatch,
):
    def unexpected_bind(*_args, **_kwargs):
        raise AssertionError("Bootstrap identity must not establish an RLS tenant.")

    monkeypatch.setattr(
        deps_module, "establish_validated_tenant_context", unexpected_bind
    )
    response = api_context.client.get(
        "/api/v1/me",
        headers={"X-User-ID": str(seeded_tenant.user_one_id)},
    )
    assert response.status_code == 200
    assert response.json()["memberships"][0]["organization_id"] == str(
        seeded_tenant.organization_one_id
    )
