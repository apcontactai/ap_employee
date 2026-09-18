from uuid import UUID

from app.domain.models import Vendor
from tests.conftest import ApiTestContext, SeededTenant


def test_vendor_creation_listing_retrieval_and_tenant_isolation(
    api_context: ApiTestContext, seeded_tenant: SeededTenant, grant_permissions) -> None:
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, "vendor.create", "vendor.read")
    grant_permissions(seeded_tenant.user_two_id, seeded_tenant.organization_two_id, "vendor.read")
    client = api_context.client
    organization_one = seeded_tenant.organization_one_id
    organization_two = seeded_tenant.organization_two_id

    created = client.post(
        f"/api/v1/organizations/{organization_one}/vendors",
        headers=seeded_tenant.headers_for_one(),
        json={"name": "Acme Supplies", "tax_identifier": "GSTIN-123"},
    )
    assert created.status_code == 201
    vendor_id = UUID(created.json()["id"])

    listed = client.get(
        f"/api/v1/organizations/{organization_one}/vendors",
        headers=seeded_tenant.headers_for_one(),
    )
    assert listed.status_code == 200
    assert [vendor["id"] for vendor in listed.json()] == [str(vendor_id)]

    retrieved = client.get(
        f"/api/v1/organizations/{organization_one}/vendors/{vendor_id}",
        headers=seeded_tenant.headers_for_one(),
    )
    assert retrieved.status_code == 200
    assert retrieved.json()["organization_id"] == str(organization_one)

    cross_tenant = client.get(
        f"/api/v1/organizations/{organization_two}/vendors/{vendor_id}",
        headers=seeded_tenant.headers_for_two(),
    )
    assert cross_tenant.status_code == 404

    mismatched_context = client.get(
        f"/api/v1/organizations/{organization_one}/vendors",
        headers=seeded_tenant.headers_for_two(),
    )
    assert mismatched_context.status_code == 403

    session = api_context.session_factory()
    try:
        assert session.query(Vendor).count() == 1
    finally:
        session.close()

