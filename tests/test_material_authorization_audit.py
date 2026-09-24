from __future__ import annotations

import json
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, func, select

import app.services.workflow as workflow_module
from app.audit.service import persist_material_authorization_denial
from app.db.session import get_audit_db
from app.domain.enums import InvoiceStatus, MembershipStatus
from app.domain.models import (
    AuditEvent,
    Invoice,
    InvoiceVersion,
    OrganizationMembership,
    Vendor,
)
from app.domain.permissions import PermissionCode as P
from app.main import app
from app.services.workflow import InvoiceWorkflowService


def _seed_invoice(api_context, seeded_tenant, status: InvoiceStatus) -> tuple[UUID, UUID]:
    with api_context.session_factory.begin() as db:
        vendor = Vendor(
            organization_id=seeded_tenant.organization_one_id,
            name=f"Material audit vendor {uuid4()}",
        )
        db.add(vendor)
        db.flush()
        invoice = Invoice(
            organization_id=seeded_tenant.organization_one_id,
            vendor_id=vendor.id,
            invoice_number="MATERIAL-001",
            currency="INR",
            subtotal=Decimal("100.00"),
            tax=Decimal("18.00"),
            total=Decimal("118.00"),
            status=status,
        )
        db.add(invoice)
        db.flush()
        version = InvoiceVersion(
            organization_id=seeded_tenant.organization_one_id,
            invoice_id=invoice.id,
            version_number=1,
            origin="DIRECT_ENTRY",
            vendor_id=vendor.id,
            invoice_number=invoice.invoice_number,
            invoice_date=invoice.invoice_date,
            currency=invoice.currency,
            subtotal=invoice.subtotal,
            tax=invoice.tax,
            total=invoice.total,
            created_by_actor_type="HUMAN",
            created_by_user_id=seeded_tenant.user_one_id,
        )
        db.add(version)
        db.flush()
        invoice.current_version_id = version.id
        return vendor.id, invoice.id


def _denial_events(api_context) -> list[AuditEvent]:
    with api_context.session_factory() as db:
        return list(
            db.scalars(
                select(AuditEvent).where(
                    AuditEvent.event_type == "authorization.material_denied"
                )
            )
        )


def _assert_denial_event(
    event: AuditEvent,
    *,
    seeded_tenant,
    action: str,
    permission: P,
    reason: str = "required_permission_not_granted",
    attempted_entity_type: str,
    attempted_entity_id: UUID | None = None,
) -> None:
    assert event.organization_id == seeded_tenant.organization_one_id
    assert event.actor_user_id == seeded_tenant.user_one_id
    assert event.entity_type == "authorization_attempt"
    assert event.event_metadata == {
        "actor_type": "HUMAN",
        "action": action,
        "authorization": {
            "decision": "DENIED",
            "required_permissions": [permission.value],
            "reason": reason,
        },
        "attempted_target": {
            "entity_type": attempted_entity_type,
            "existing_resource_verified": False,
            **(
                {
                    "entity_id": str(attempted_entity_id),
                    "reference_source": "request_path",
                }
                if attempted_entity_id is not None
                else {}
            ),
        },
    }


@pytest.mark.parametrize(
    ("action", "initial_status", "audit_action", "permission"),
    [
        (
            "approve",
            InvoiceStatus.READY_FOR_APPROVAL,
            "invoice.approve",
            P.APPROVAL_DECIDE,
        ),
        (
            "complete",
            InvoiceStatus.APPROVED,
            "invoice.complete",
            P.INVOICE_COMPLETE,
        ),
    ],
)
def test_workflow_permission_denial_is_durable_without_workflow_mutation(
    api_context,
    seeded_tenant,
    action,
    initial_status,
    audit_action,
    permission,
):
    _, invoice_id = _seed_invoice(api_context, seeded_tenant, initial_status)

    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/workflow/{action}",
        headers=seeded_tenant.headers_for_one(),
    )

    assert response.status_code == 403
    with api_context.session_factory() as db:
        assert db.get(Invoice, invoice_id).status == initial_status
        assert db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.event_type == "invoice.workflow.transitioned")
        ) == 0
    events = _denial_events(api_context)
    assert len(events) == 1
    _assert_denial_event(
        events[0],
        seeded_tenant=seeded_tenant,
        action=audit_action,
        permission=permission,
        attempted_entity_type="invoice",
        attempted_entity_id=invoice_id,
    )


def test_correction_denial_does_not_change_invoice(api_context, seeded_tenant):
    vendor_id, invoice_id = _seed_invoice(
        api_context,
        seeded_tenant,
        InvoiceStatus.NEEDS_REVIEW,
    )

    response = api_context.client.patch(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/review",
        headers=seeded_tenant.headers_for_one(),
        json={
            "vendor_id": str(vendor_id),
            "invoice_number": "UNAUTHORIZED-CHANGE",
            "currency": "USD",
            "total": "999.00",
        },
    )

    assert response.status_code == 403
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, invoice_id)
        assert invoice.invoice_number == "MATERIAL-001"
        assert invoice.currency == "INR"
        assert invoice.total == Decimal("118.00")
        assert invoice.status == InvoiceStatus.NEEDS_REVIEW
    events = _denial_events(api_context)
    assert len(events) == 1
    _assert_denial_event(
        events[0],
        seeded_tenant=seeded_tenant,
        action="invoice.correct",
        permission=P.INVOICE_CORRECT,
        attempted_entity_type="invoice",
        attempted_entity_id=invoice_id,
    )


def test_pointerless_invoice_rejects_correction_before_mutation_or_success_audit(
    api_context,
    seeded_tenant,
    grant_permissions,
):
    vendor_id, invoice_id = _seed_invoice(
        api_context,
        seeded_tenant,
        InvoiceStatus.NEEDS_REVIEW,
    )
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        P.INVOICE_CORRECT,
    )
    with api_context.session_factory.begin() as db:
        invoice = db.get(Invoice, invoice_id)
        invoice.current_version_id = None

    response = api_context.client.patch(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/review",
        headers={**seeded_tenant.headers_for_one(), "If-Match": '"1"'},
        json={
            "vendor_id": str(vendor_id),
            "invoice_number": "MUST-NOT-BE-WRITTEN",
            "invoice_date": None,
            "currency": "USD",
            "subtotal": "800.00",
            "tax": "144.00",
            "total": "944.00",
            "reason": "Pointerless invoices cannot be corrected",
        },
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Invoice has no valid authoritative current version."
    }
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, invoice_id)
        assert invoice.status == InvoiceStatus.NEEDS_REVIEW
        assert invoice.invoice_number == "MATERIAL-001"
        assert invoice.currency == "INR"
        assert invoice.subtotal == Decimal("100.00")
        assert invoice.tax == Decimal("18.00")
        assert invoice.total == Decimal("118.00")
        assert db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.event_type == "invoice.updated_after_review")
        ) == 0


def test_vendor_creation_denial_is_safe_and_secret_free(api_context, seeded_tenant):
    body_secret = "BODY-SECRET-SENTINEL"
    header_secret = "HEADER-SECRET-SENTINEL"
    cookie_secret = "COOKIE-SECRET-SENTINEL"

    api_context.client.cookies.set("untrusted_audit_cookie", cookie_secret)
    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/vendors",
        headers={
            **seeded_tenant.headers_for_one(),
            "X-Untrusted-Audit-Data": header_secret,
        },
        json={"name": body_secret, "tax_identifier": body_secret},
    )

    assert response.status_code == 403
    with api_context.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Vendor)) == 0
    events = _denial_events(api_context)
    assert len(events) == 1
    _assert_denial_event(
        events[0],
        seeded_tenant=seeded_tenant,
        action="vendor.create",
        permission=P.VENDOR_CREATE,
        attempted_entity_type="vendor",
    )
    serialized_metadata = json.dumps(events[0].event_metadata, sort_keys=True)
    assert body_secret not in serialized_metadata
    assert header_secret not in serialized_metadata
    assert cookie_secret not in serialized_metadata


def test_inactive_membership_denial_uses_verified_attribution(
    api_context,
    seeded_tenant,
):
    with api_context.session_factory.begin() as db:
        membership = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.user_id == seeded_tenant.user_one_id,
                OrganizationMembership.organization_id
                == seeded_tenant.organization_one_id,
            )
        )
        membership.status = MembershipStatus.INACTIVE

    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/vendors",
        headers=seeded_tenant.headers_for_one(),
        json={"name": "Denied inactive membership"},
    )

    assert response.status_code == 403
    events = _denial_events(api_context)
    assert len(events) == 1
    _assert_denial_event(
        events[0],
        seeded_tenant=seeded_tenant,
        action="vendor.create",
        permission=P.VENDOR_CREATE,
        reason="inactive_membership",
        attempted_entity_type="vendor",
    )


def test_missing_membership_and_organization_mismatch_are_not_tenant_attributed(
    api_context,
    seeded_tenant,
):
    missing_membership = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_two_id}/vendors",
        headers={
            "X-Organization-ID": str(seeded_tenant.organization_two_id),
            "X-User-ID": str(seeded_tenant.user_one_id),
        },
        json={"name": "No membership"},
    )
    mismatched_context = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/vendors",
        headers={
            "X-Organization-ID": str(seeded_tenant.organization_two_id),
            "X-User-ID": str(seeded_tenant.user_one_id),
        },
        json={"name": "Mismatched organization"},
    )

    assert missing_membership.status_code == 403
    assert mismatched_context.status_code == 403
    assert _denial_events(api_context) == []


def test_audit_write_failure_is_fail_closed(api_context, seeded_tenant, monkeypatch):
    rollback_observed = []

    def failing_audit_db():
        session = api_context.session_factory()
        original_rollback = session.rollback

        def fail_commit():
            session.flush()
            raise RuntimeError("INTERNAL-DATABASE-SECRET-SENTINEL")

        def track_rollback():
            rollback_observed.append(True)
            original_rollback()
            raise RuntimeError("INTERNAL-ROLLBACK-SECRET-SENTINEL")

        monkeypatch.setattr(session, "commit", fail_commit)
        monkeypatch.setattr(session, "rollback", track_rollback)
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_audit_db] = failing_audit_db
    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/vendors",
        headers=seeded_tenant.headers_for_one(),
        json={"name": "Must not exist"},
    )

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Authorization audit service is temporarily unavailable."
    }
    assert "INTERNAL-DATABASE-SECRET-SENTINEL" not in response.text
    assert "INTERNAL-ROLLBACK-SECRET-SENTINEL" not in response.text
    assert rollback_observed == [True]
    with api_context.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Vendor)) == 0
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_request_rollback_precedes_independent_audit_commit_with_static_pool(
    api_context,
    seeded_tenant,
):
    with api_context.session_factory.begin() as setup_db:
        vendor = Vendor(
            organization_id=seeded_tenant.organization_one_id,
            name="Original vendor name",
        )
        setup_db.add(vendor)
        setup_db.flush()
        vendor_id = vendor.id

    request_db = api_context.session_factory()
    audit_db = api_context.session_factory()
    transaction_order = []
    event.listen(
        request_db,
        "after_rollback",
        lambda _: transaction_order.append("request_rollback"),
    )
    event.listen(
        audit_db,
        "after_commit",
        lambda _: transaction_order.append("audit_commit"),
    )
    try:
        dirty_vendor = request_db.get(Vendor, vendor_id)
        dirty_vendor.name = "Dirty request-session mutation"
        request_db.flush()

        persist_material_authorization_denial(
            request_db=request_db,
            audit_db=audit_db,
            organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id,
            action="vendor.create",
            required_permissions=[P.VENDOR_CREATE],
            reason="required_permission_not_granted",
            attempted_entity_type="vendor",
            attempted_entity_id=None,
        )
    finally:
        request_db.close()
        audit_db.close()

    assert transaction_order == ["request_rollback", "audit_commit"]
    with api_context.session_factory() as db:
        assert db.get(Vendor, vendor_id).name == "Original vendor name"
        events = list(
            db.scalars(
                select(AuditEvent).where(
                    AuditEvent.event_type == "authorization.material_denied"
                )
            )
        )
        assert len(events) == 1


def test_successful_vendor_and_correction_events_record_atomic_allowed_evidence(
    api_context,
    seeded_tenant,
    grant_permissions,
):
    vendor_id, invoice_id = _seed_invoice(
        api_context,
        seeded_tenant,
        InvoiceStatus.NEEDS_REVIEW,
    )
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        P.VENDOR_CREATE,
        P.INVOICE_CORRECT,
    )

    created = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}/vendors",
        headers=seeded_tenant.headers_for_one(),
        json={"name": "Authorized vendor"},
    )
    corrected = api_context.client.patch(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/review",
        headers={**seeded_tenant.headers_for_one(), "If-Match": '"1"'},
        json={
            "vendor_id": str(vendor_id),
            "invoice_number": "AUTHORIZED-CORRECTION",
            "invoice_date": None,
            "currency": "INR",
            "subtotal": "100.00",
            "tax": "18.00",
            "total": "118.00",
            "reason": "Authorized review correction",
        },
    )

    assert created.status_code == 201
    assert corrected.status_code == 200
    with api_context.session_factory() as db:
        vendor_event = db.scalar(
            select(AuditEvent).where(AuditEvent.event_type == "vendor.created")
        )
        correction_event = db.scalar(
            select(AuditEvent).where(
                AuditEvent.event_type == "invoice.updated_after_review"
            )
        )
        assert vendor_event.event_metadata == {
            "actor_type": "HUMAN",
            "authorization": {
                "decision": "ALLOWED",
                "required_permissions": [P.VENDOR_CREATE.value],
            },
        }
        assert correction_event.event_metadata["actor_type"] == "HUMAN"
        assert correction_event.event_metadata["authorization"] == {
            "decision": "ALLOWED",
            "required_permissions": [P.INVOICE_CORRECT.value],
        }
        invoice = db.get(Invoice, invoice_id)
        assert invoice.invoice_number == "MATERIAL-001"
        current_version = db.get(InvoiceVersion, invoice.current_version_id)
        assert current_version.invoice_number == "AUTHORIZED-CORRECTION"


def test_successful_material_action_rolls_back_state_and_events_on_audit_failure(
    api_context,
    seeded_tenant,
    monkeypatch,
):
    _, invoice_id = _seed_invoice(
        api_context,
        seeded_tenant,
        InvoiceStatus.READY_FOR_APPROVAL,
    )
    original_record = workflow_module.record_audit_event

    def fail_allowed_audit(*args, **kwargs):
        if kwargs.get("event_type") == "invoice.approved":
            raise RuntimeError("audit staging failed")
        return original_record(*args, **kwargs)

    monkeypatch.setattr(workflow_module, "record_audit_event", fail_allowed_audit)
    with api_context.session_factory() as request_db:
        with pytest.raises(RuntimeError, match="audit staging failed"):
            InvoiceWorkflowService(request_db).approve(
                organization_id=seeded_tenant.organization_one_id,
                invoice_id=invoice_id,
                actor_user_id=seeded_tenant.user_one_id,
            )

    with api_context.session_factory() as db:
        assert db.get(Invoice, invoice_id).status == InvoiceStatus.READY_FOR_APPROVAL
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0
