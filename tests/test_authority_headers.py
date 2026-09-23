from collections import Counter

import pytest
from sqlalchemy import func, select

import app.api.deps as deps_module
import app.api.identity as identity_module
import app.api.routers.auth as auth_module
from app.db.base import Base
from app.domain.models import AuditEvent, Vendor
from app.domain.permissions import PermissionCode as P
from tests.test_oidc_authentication import (
    ISSUER,
    MockOidcProvider,
    bind_identity,
    configure_oidc,
    signing_keys,
    token_for,
)


@pytest.fixture
def oidc_authority(api_context, seeded_tenant, monkeypatch, signing_keys):
    provider = MockOidcProvider(ISSUER, [signing_keys[0]])
    configure_oidc(api_context, monkeypatch, provider.verifier())
    bind_identity(api_context, seeded_tenant.user_one_id)
    return provider, f"Bearer {token_for(signing_keys[0])}"


@pytest.fixture
def authority_observations(monkeypatch):
    """Observe the real dependencies without replacing their decisions."""
    observed = {"raw_header_counts": [], "membership_queries": [], "bindings": []}
    original_credentials = identity_module.require_unambiguous_human_credentials
    original_membership = deps_module._get_membership
    original_bind = deps_module.establish_validated_tenant_context

    def credentials(request, settings, *, x_user_id):
        # Store counts only, never credentials. TestClient must preserve fields.
        observed["raw_header_counts"].append(Counter(
            name.lower() for name, _ in request.scope["headers"]
        ))
        return original_credentials(request, settings, x_user_id=x_user_id)

    def membership(*args, **kwargs):
        observed["membership_queries"].append(True)
        return original_membership(*args, **kwargs)

    def bind(*args, **kwargs):
        observed["bindings"].append(True)
        return original_bind(*args, **kwargs)

    monkeypatch.setattr(identity_module, "require_unambiguous_human_credentials", credentials)
    monkeypatch.setattr(auth_module, "require_unambiguous_human_credentials", credentials)
    monkeypatch.setattr(deps_module, "_get_membership", membership)
    monkeypatch.setattr(deps_module, "establish_validated_tenant_context", bind)
    return observed


def _row_counts(api_context):
    with api_context.session_factory() as db:
        return {
            table.name: db.scalar(select(func.count()).select_from(table))
            for table in Base.metadata.sorted_tables
        }


def _vendor_url(seeded_tenant, organization_id=None):
    organization = organization_id or seeded_tenant.organization_one_id
    return f"/api/v1/organizations/{organization}/vendors"


DUPLICATE_CASES = [
    ("authorization", "valid", "invalid"),
    ("authorization", "invalid", "valid"),
    ("authorization", "valid", "basic"),
    ("authorization", "basic", "valid"),
    ("authorization", "valid", "valid"),
    ("organization", "matching", "conflicting"),
    ("organization", "conflicting", "matching"),
    ("organization", "matching", "matching"),
]


def _authority_headers(seeded_tenant, bearer, kind, first, second, *, combined=False):
    values = {
        "valid": bearer,
        "invalid": "Bearer invalid",
        "basic": "Basic invalid",
        "matching": str(seeded_tenant.organization_one_id),
        "conflicting": str(seeded_tenant.organization_two_id),
    }
    if kind == "authorization":
        headers = [("X-Organization-ID", values["matching"])]
        names = ("Authorization", "aUtHoRiZaTiOn")
    else:
        headers = [("Authorization", bearer)]
        names = ("X-Organization-ID", "x-oRgAnIzAtIoN-iD")
    if combined:
        headers.append((names[0], f"{values[first]}, {values[second]}"))
    else:
        headers.extend([(names[0], values[first]), (names[1], values[second])])
    return headers


@pytest.mark.parametrize("kind,first,second", DUPLICATE_CASES)
@pytest.mark.parametrize(
    "method,granted",
    [("GET", True), ("POST", True), ("POST", False)],
    ids=["ordinary", "material-with-grant", "material-without-grant"],
)
def test_duplicate_authority_fields_rejected_before_trust(
    api_context, seeded_tenant, grant_permissions, oidc_authority,
    authority_observations, kind, first, second, method, granted,
):
    provider, bearer = oidc_authority
    if granted:
        grant_permissions(
            seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
            P.VENDOR_READ if method == "GET" else P.VENDOR_CREATE,
        )
    before = _row_counts(api_context)
    response = api_context.client.request(
        method, _vendor_url(seeded_tenant),
        headers=_authority_headers(seeded_tenant, bearer, kind, first, second),
        json={"name": "Must not be created"} if method == "POST" else None,
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Request headers are ambiguous."}
    header_name = b"authorization" if kind == "authorization" else b"x-organization-id"
    assert len(authority_observations["raw_header_counts"]) == 1
    assert authority_observations["raw_header_counts"][0][header_name] == 2
    assert provider.discovery_calls == provider.jwks_calls == 0
    assert authority_observations["membership_queries"] == []
    assert authority_observations["bindings"] == []
    assert _row_counts(api_context) == before


@pytest.mark.parametrize("method,path", [("GET", "/me"), ("POST", "/auth/logout")])
def test_duplicate_authorization_is_rejected_at_shared_authentication_entry_points(
    api_context, oidc_authority, authority_observations, method, path,
):
    provider, bearer = oidc_authority
    before = _row_counts(api_context)
    response = api_context.client.request(
        method, f"/api/v1{path}",
        headers=[("Authorization", bearer), ("authorization", bearer)],
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "Request headers are ambiguous."}
    assert authority_observations["raw_header_counts"][0][b"authorization"] == 2
    assert provider.discovery_calls == provider.jwks_calls == 0
    assert _row_counts(api_context) == before


@pytest.mark.parametrize("first,second", [("one", "two"), ("two", "one"), ("one", "one")])
def test_duplicate_development_identity_cannot_choose_a_user(
    api_context, seeded_tenant, authority_observations, first, second,
):
    response = api_context.client.get(
        "/api/v1/me",
        headers=[
            ("X-User-ID", str(getattr(seeded_tenant, f"user_{first}_id"))),
            ("x-uSeR-iD", str(getattr(seeded_tenant, f"user_{second}_id"))),
        ],
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "Request headers are ambiguous."}
    assert authority_observations["raw_header_counts"][0][b"x-user-id"] == 2


@pytest.mark.parametrize("kind,first,second", DUPLICATE_CASES)
def test_comma_combined_authority_is_not_accepted_as_one_valid_assertion(
    api_context, seeded_tenant, grant_permissions, oidc_authority,
    authority_observations, kind, first, second,
):
    _, bearer = oidc_authority
    grant_permissions(
        seeded_tenant.user_one_id, seeded_tenant.organization_one_id, P.VENDOR_CREATE,
    )
    before = _row_counts(api_context)
    response = api_context.client.post(
        _vendor_url(seeded_tenant),
        headers=_authority_headers(
            seeded_tenant, bearer, kind, first, second, combined=True,
        ),
        json={"name": "Must not be created"},
    )
    # Existing JWT/UUID validation rejects comma-combined single fields.
    assert response.status_code == (401 if kind == "authorization" else 422)
    assert authority_observations["membership_queries"] == []
    assert authority_observations["bindings"] == []
    assert _row_counts(api_context) == before


def test_single_headers_preserve_authentication_membership_rbac_and_material_audit(
    api_context, seeded_tenant, grant_permissions, oidc_authority,
):
    provider, bearer = oidc_authority
    headers = [
        ("Authorization", bearer),
        ("X-Organization-ID", str(seeded_tenant.organization_one_id)),
        ("X-Unrelated", "first"),
        ("x-unrelated", "second"),
    ]
    me = api_context.client.get("/api/v1/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["user_id"] == str(seeded_tenant.user_one_id)
    assert provider.discovery_calls == provider.jwks_calls == 1
    url = _vendor_url(seeded_tenant)
    assert api_context.client.get(url, headers=headers).status_code == 403
    grant_permissions(
        seeded_tenant.user_one_id, seeded_tenant.organization_one_id, P.VENDOR_READ,
    )
    assert api_context.client.get(url, headers=headers).status_code == 200

    denied = api_context.client.post(url, headers=headers, json={"name": "Denied"})
    assert denied.status_code == 403
    with api_context.session_factory() as db:
        denial = db.scalars(select(AuditEvent)).one()
        assert denial.event_type == "authorization.material_denied"
        assert denial.organization_id == seeded_tenant.organization_one_id
        assert denial.actor_user_id == seeded_tenant.user_one_id
        assert denial.event_metadata["authorization"] == {
            "decision": "DENIED",
            "required_permissions": [P.VENDOR_CREATE.value],
            "reason": "required_permission_not_granted",
        }
        assert db.scalar(select(func.count()).select_from(Vendor)) == 0

    grant_permissions(
        seeded_tenant.user_one_id, seeded_tenant.organization_one_id, P.VENDOR_CREATE,
    )
    created = api_context.client.post(url, headers=headers, json={"name": "Allowed"})
    assert created.status_code == 201
    with api_context.session_factory() as db:
        allowed = db.scalars(select(AuditEvent).where(
            AuditEvent.event_type == "vendor.created"
        )).one()
        assert allowed.event_metadata["authorization"]["decision"] == "ALLOWED"

    before = _row_counts(api_context)
    other_org_headers = [
        ("Authorization", bearer),
        ("X-Organization-ID", str(seeded_tenant.organization_two_id)),
    ]
    for target in (url, _vendor_url(seeded_tenant, seeded_tenant.organization_two_id)):
        # First a path/header mismatch, then a matching context without membership.
        response = api_context.client.post(
            target, headers=other_org_headers, json={"name": "Must not exist"},
        )
        assert response.status_code == 403
    assert _row_counts(api_context) == before
