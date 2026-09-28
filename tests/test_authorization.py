from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.ai.dependencies import get_extraction_service
from app.db.base import Base
from app.domain.enums import EmployeeStatus, EmployeeType, MembershipStatus
from app.domain.models import (
    AuditEvent,
    Employee,
    MembershipRoleAssignment,
    OrganizationMembership,
    Permission,
    Role,
    RolePermission,
)
from app.domain.permissions import PermissionCode as P
from app.main import app
from app.services.authorization import AuthorizationDeniedError, TenantContext, require_permissions


def vendors_url(organization):
    return f"/api/v1/organizations/{organization}/vendors"


def test_membership_alone_denies_and_explicit_permission_allows(api_context, seeded_tenant, grant_permissions):
    url = vendors_url(seeded_tenant.organization_one_id)
    headers = {**seeded_tenant.headers_for_one(), "X-Role": "ADMIN", "X-Permissions": "*"}
    assert api_context.client.get(url, headers=headers).status_code == 403
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, P.VENDOR_READ)
    assert api_context.client.get(url, headers=headers).status_code == 200
    assert api_context.client.post(url, headers=headers, json={"name": "Denied"}).status_code == 403


@pytest.mark.parametrize("required", [[], ["*"], ["unknown"], ["vendor.read", "unknown"]])
def test_default_deny_unknown_and_empty_requirements(api_context, seeded_tenant, grant_permissions, required):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, P.VENDOR_READ)
    with api_context.session_factory() as db:
        with pytest.raises(AuthorizationDeniedError):
            require_permissions(db, TenantContext(seeded_tenant.organization_one_id, seeded_tenant.user_one_id), required)


def test_roles_combine_and_assignment_removal_revokes(api_context, seeded_tenant, grant_permissions):
    first = grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, P.INVOICE_PROCESS)
    context = TenantContext(seeded_tenant.organization_one_id, seeded_tenant.user_one_id)
    with api_context.session_factory() as db:
        with pytest.raises(AuthorizationDeniedError):
            require_permissions(db, context, [P.INVOICE_PROCESS, P.DOCUMENT_READ])
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, P.DOCUMENT_READ)
    with api_context.session_factory() as db:
        require_permissions(db, context, [P.INVOICE_PROCESS, P.DOCUMENT_READ])
        db.delete(db.get(MembershipRoleAssignment, first))
        db.commit()
        with pytest.raises(AuthorizationDeniedError):
            require_permissions(db, context, [P.INVOICE_PROCESS, P.DOCUMENT_READ])


def test_inactive_membership_denies_despite_grants(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, P.VENDOR_READ)
    with api_context.session_factory.begin() as db:
        db.scalar(select(OrganizationMembership).where(
            OrganizationMembership.user_id == seeded_tenant.user_one_id
        )).status = MembershipStatus.INACTIVE
    context = TenantContext(seeded_tenant.organization_one_id, seeded_tenant.user_one_id)
    with api_context.session_factory() as db:
        with pytest.raises(AuthorizationDeniedError):
            require_permissions(db, context, [P.VENDOR_READ])
    assert api_context.client.get(vendors_url(context.organization_id),
                                  headers=seeded_tenant.headers_for_one()).status_code == 403


def test_independent_organization_grants_and_wrong_organization(api_context, seeded_tenant, grant_permissions):
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, P.VENDOR_READ)
    headers = {**seeded_tenant.headers_for_one(), "X-Organization-ID": str(seeded_tenant.organization_two_id)}
    target = vendors_url(seeded_tenant.organization_two_id)
    assert api_context.client.get(target, headers=headers).status_code == 403
    with api_context.session_factory.begin() as db:
        db.add(OrganizationMembership(user_id=seeded_tenant.user_one_id,
            organization_id=seeded_tenant.organization_two_id, status=MembershipStatus.ACTIVE))
    # Org A's role must not authorize B even after B membership exists.
    assert api_context.client.get(target, headers=headers).status_code == 403
    grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_two_id, P.VENDOR_CREATE)
    assert api_context.client.post(target, headers=headers, json={"name": "Org B"}).status_code == 201
    assert api_context.client.get(target, headers=headers).status_code == 403
    assert api_context.client.post(vendors_url(seeded_tenant.organization_one_id),
        headers=seeded_tenant.headers_for_one(), json={"name": "Org A"}).status_code == 403


@pytest.mark.parametrize("assignment_org", ["one", "two"])
def test_database_rejects_cross_organization_assignment(api_context, seeded_tenant, assignment_org):
    with api_context.session_factory() as db:
        membership = db.scalar(select(OrganizationMembership).where(
            OrganizationMembership.user_id == seeded_tenant.user_one_id))
        role = Role(organization_id=seeded_tenant.organization_two_id, key="READER", name="Reader")
        db.add(role)
        db.flush()
        organization = getattr(seeded_tenant, f"organization_{assignment_org}_id")
        db.add(MembershipRoleAssignment(organization_id=organization, membership_id=membership.id, role_id=role.id))
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


def test_employee_configuration_is_not_human_authority(api_context, seeded_tenant):
    with api_context.session_factory.begin() as db:
        employee = Employee(organization_id=seeded_tenant.organization_one_id, name="Test AI",
            employee_type=EmployeeType.ACCOUNTS_PAYABLE, status=EmployeeStatus.ACTIVE,
            configuration={"permissions": ["*"], "is_admin": True})
        db.add(employee)
        db.flush()
        employee_id = employee.id
    with api_context.session_factory() as db:
        with pytest.raises(AuthorizationDeniedError):
            require_permissions(db, db.get(Employee, employee_id), [P.VENDOR_READ])
        with pytest.raises(AuthorizationDeniedError):
            require_permissions(db, TenantContext(seeded_tenant.organization_one_id, employee_id), [P.VENDOR_READ])
    headers = {**seeded_tenant.headers_for_one(), "X-User-ID": str(employee_id)}
    assert api_context.client.get(vendors_url(seeded_tenant.organization_one_id), headers=headers).status_code == 401


# Real HTTP denial checks: no mocked authorization dependency or universal grants.
ROUTES = [
    ("GET", "/vendors", [P.VENDOR_READ], 200),
    ("GET", "/vendors/{vendor}", [P.VENDOR_READ], 404),
    ("POST", "/vendors", [P.VENDOR_CREATE], 201),
    ("GET", "/invoices", [P.INVOICE_READ], 200),
    ("GET", "/invoices/{invoice}", [P.INVOICE_READ], 404),
    ("POST", "/invoices", [P.INVOICE_CREATE], 404),
    ("POST", "/invoices/{invoice}/documents", [P.DOCUMENT_UPLOAD], 404),
    ("GET", "/invoices/{invoice}/documents/{document}", [P.DOCUMENT_READ], 404),
    ("GET", "/invoices/{invoice}/extraction", [P.DOCUMENT_READ], 404),
    ("GET", "/invoices/{invoice}/extractions", [P.DOCUMENT_READ], 404),
    ("GET", "/invoices/{invoice}/extractions/{extraction}", [P.DOCUMENT_READ], 404),
    (
        "POST",
        "/invoices/{invoice}/extractions/{extraction}/promote",
        [P.INVOICE_CORRECT, P.DOCUMENT_READ],
        404,
    ),
    ("POST", "/invoices/{invoice}/documents/{document}/extract", [P.INVOICE_PROCESS, P.DOCUMENT_READ], 404),
    ("POST", "/invoices/{invoice}/workflow/process", [P.INVOICE_PROCESS, P.DOCUMENT_READ], 404),
    ("POST", "/invoices/{invoice}/validate", [P.INVOICE_PROCESS], 404),
    ("PATCH", "/invoices/{invoice}/review", [P.INVOICE_CORRECT], 404),
    ("POST", "/invoices/{invoice}/reconciliation", [P.INVOICE_REVIEW, P.DOCUMENT_READ], 404),
    ("POST", "/invoices/{invoice}/workflow/ready-for-approval", [P.INVOICE_REVIEW], 404),
    ("POST", "/invoices/{invoice}/workflow/exception", [P.INVOICE_REVIEW], 404),
    ("POST", "/invoices/{invoice}/workflow/restart", [P.INVOICE_REVIEW], 404),
    ("POST", "/invoices/{invoice}/workflow/approve", [P.APPROVAL_DECIDE], 404),
    ("POST", "/invoices/{invoice}/workflow/complete", [P.INVOICE_COMPLETE], 404),
]

MATERIAL_ROUTE_DENIALS = {
    ("POST", "/vendors"): ("vendor.create", P.VENDOR_CREATE, "vendor"),
    (
        "PATCH",
        "/invoices/{invoice}/review",
    ): ("invoice.correct", P.INVOICE_CORRECT, "invoice"),
    (
        "POST",
        "/invoices/{invoice}/extractions/{extraction}/promote",
    ): (
        "invoice.promote_candidate",
        (P.INVOICE_CORRECT, P.DOCUMENT_READ),
        "invoice",
    ),
    (
        "POST",
        "/invoices/{invoice}/workflow/approve",
    ): ("invoice.approve", P.APPROVAL_DECIDE, "invoice"),
    (
        "POST",
        "/invoices/{invoice}/workflow/complete",
    ): ("invoice.complete", P.INVOICE_COMPLETE, "invoice"),
}


@pytest.mark.parametrize("method,path,codes,allowed_status", ROUTES)
def test_route_permission_and_denial_before_side_effects(
    api_context, seeded_tenant, grant_permissions, method, path, codes, allowed_status,
):
    vendor, invoice, document = uuid4(), uuid4(), uuid4()
    target = f"/api/v1/organizations/{seeded_tenant.organization_one_id}" + path.format(
        vendor=vendor,
        invoice=invoice,
        document=document,
        extraction=uuid4(),
    )
    kwargs = {"params": {"extraction_id": str(uuid4())}}
    if path.endswith("/documents"):
        kwargs["files"] = {"file": ("invoice.pdf", b"untrusted content", "application/pdf")}
    elif path.endswith("/review"):
        kwargs["json"] = {
            "vendor_id": str(vendor),
            "invoice_number": "REVIEW-001",
            "invoice_date": None,
            "currency": "INR",
            "subtotal": None,
            "tax": None,
            "total": None,
            "reason": "Review needed",
        }
    elif path.endswith("/promote"):
        kwargs["json"] = {"reason": "Accept candidate"}
    else:
        kwargs["json"] = {"vendor_id": str(vendor), "name": "Test vendor", "reason": "Review needed"}
    calls = []
    class CountingExtractor:
        async def extract(self, *args):
            calls.append(args)
            raise AssertionError("Extraction must not be invoked")
    app.dependency_overrides[get_extraction_service] = lambda: CountingExtractor()
    def snapshot(*, include_audit_events=True):
        with api_context.session_factory() as db:
            return {table.name: db.scalar(select(func.count()).select_from(table))
                    for table in Base.metadata.sorted_tables
                    if include_audit_events or table.name != "audit_events"}
    def request():
        headers = seeded_tenant.headers_for_one()
        if path.endswith("/review") or path.endswith("/promote"):
            headers = {**headers, "If-Match": '"1"'}
        return api_context.client.request(method, target, headers=headers, **kwargs)
    before_all = snapshot()
    before = snapshot(include_audit_events=False)
    with api_context.session_factory() as db:
        before_audit_ids = set(db.scalars(select(AuditEvent.id)))
    files_before = list(api_context.storage_root.rglob("*"))
    assert request().status_code == 403
    assert snapshot(include_audit_events=False) == before
    assert list(api_context.storage_root.rglob("*")) == files_before and calls == []
    material = MATERIAL_ROUTE_DENIALS.get((method, path))
    with api_context.session_factory() as db:
        denial_events = list(
            db.scalars(
                select(AuditEvent).where(
                    AuditEvent.id.not_in(before_audit_ids),
                    AuditEvent.event_type == "authorization.material_denied",
                )
            )
        )
    if material is None:
        assert denial_events == []
        assert snapshot() == before_all
    else:
        action, required_permission, entity_type = material
        required_permissions = (
            required_permission
            if isinstance(required_permission, tuple)
            else (required_permission,)
        )
        assert len(denial_events) == 1
        event = denial_events[0]
        assert event.organization_id == seeded_tenant.organization_one_id
        assert event.actor_user_id == seeded_tenant.user_one_id
        assert event.entity_type == "authorization_attempt"
        assert event.event_metadata == {
            "actor_type": "HUMAN",
            "action": action,
            "authorization": {
                "decision": "DENIED",
                "required_permissions": sorted(
                    permission.value for permission in required_permissions
                ),
                "reason": "required_permission_not_granted",
            },
            "attempted_target": {
                "entity_type": entity_type,
                "existing_resource_verified": False,
                **(
                    {
                        "entity_id": str(invoice),
                        "reference_source": "request_path",
                    }
                    if entity_type == "invoice"
                    else {}
                ),
            },
        }
        assert snapshot()["audit_events"] == before_all["audit_events"] + 1
    if len(codes) > 1:
        grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, codes[0])
        before = snapshot(include_audit_events=False)
        before_audit_count = snapshot()["audit_events"]
        assert request().status_code == 403
        assert snapshot(include_audit_events=False) == before and calls == []
        assert snapshot()["audit_events"] == before_audit_count + (
            1 if material is not None else 0
        )
        grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, *codes[1:])
    else:
        grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, *codes)
    assert request().status_code == allowed_status


def test_rbac_constraints(api_context, seeded_tenant, grant_permissions):
    assignment_id = grant_permissions(seeded_tenant.user_one_id, seeded_tenant.organization_one_id, P.VENDOR_READ)
    with api_context.session_factory() as db:
        assignment = db.get(MembershipRoleAssignment, assignment_id)
        db.add(MembershipRoleAssignment(organization_id=assignment.organization_id,
            membership_id=assignment.membership_id, role_id=assignment.role_id))
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
        db.add(Permission(code="vendor.read"))
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
        db.add(Permission(code=" "))
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
