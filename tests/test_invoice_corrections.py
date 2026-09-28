from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

import app.services.invoice as invoice_service
from app.domain.enums import (
    ActionStatus, EmployeeStatus, EmployeeType, InvoiceStatus,
    LegalEntityStatus, WorkItemStatus, WorkItemType,
)
from app.domain.models import (
    APWorkItem,
    AuditEvent,
    Employee,
    EmployeeAction,
    Invoice,
    InvoiceLineVersion,
    InvoiceValidation,
    InvoiceVersion,
    LegalEntity,
    MembershipLegalEntityScope,
    OrganizationMembership,
    Vendor,
)
from app.domain.permissions import PermissionCode as P
from app.services.derived_result_freshness import FreshnessState, validation_freshness
from app.services.employee_action_freshness import current_invoice_action_proof
from app.services.employee_planner import plan_next_action


def test_correction_immediately_stales_prior_validation(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_invoice(api_context, seeded_tenant)
    _grant_correction(grant_permissions, seeded_tenant, P.INVOICE_PROCESS)
    with api_context.session_factory.begin() as db:
        old = InvoiceValidation(
            organization_id=seeded_tenant.organization_one_id,
            invoice_id=seed.invoice_id,
            source_invoice_version_id=seed.version_id,
            passed_checks=[], failed_checks=[], warnings=[],
        )
        db.add(old)
        db.flush()
        old_id = old.id
        employee = Employee(
            organization_id=seeded_tenant.organization_one_id,
            name="Correction freshness employee",
            employee_type=EmployeeType.ACCOUNTS_PAYABLE,
            status=EmployeeStatus.ACTIVE,
        )
        db.add(employee)
        db.flush()
        work_item = APWorkItem(
            organization_id=seeded_tenant.organization_one_id,
            employee_id=employee.id, invoice_id=seed.invoice_id,
            work_type=WorkItemType.INVOICE, status=WorkItemStatus.WORKING,
        )
        db.add(work_item)
        db.flush()
        action = EmployeeAction(
            organization_id=seeded_tenant.organization_one_id,
            employee_id=employee.id, work_item_id=work_item.id,
            action_type="VALIDATE_INVOICE", status=ActionStatus.COMPLETED,
            output_data={
                "invoice_id": str(seed.invoice_id),
                "source_invoice_version_id": str(seed.version_id),
                "validation_id": str(old.id), "is_valid": True,
            },
        )
        db.add(action)
        db.flush()
        action_id, work_item_id = action.id, work_item.id
    response = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant), json=_payload(seed),
    )
    assert response.status_code == 200, response.json()
    with api_context.session_factory() as db:
        old = db.get(InvoiceValidation, old_id)
        invoice = db.get(Invoice, seed.invoice_id)
        assert old.source_invoice_version_id == seed.version_id
        assert validation_freshness(old, invoice.current_version_id) == FreshnessState.STALE
        action = db.get(EmployeeAction, action_id)
        assert not current_invoice_action_proof(db, action=action)
        planned = plan_next_action(
            db, organization_id=seeded_tenant.organization_one_id,
            work_item_id=work_item_id,
        )
        assert planned.action_type == "CHECK_DUPLICATE"
        assert action.output_data["source_invoice_version_id"] == str(seed.version_id)
    history = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{seed.invoice_id}/validations",
        headers=seeded_tenant.headers_for_one(),
    )
    assert history.status_code == 200
    assert history.json()[0]["freshness_state"] == "STALE"


@dataclass(frozen=True)
class CorrectionSeed:
    invoice_id: UUID
    version_id: UUID
    vendor_id: UUID
    replacement_vendor_id: UUID


def _seed_invoice(
    api_context,
    seeded_tenant,
    *,
    status: InvoiceStatus = InvoiceStatus.NEEDS_REVIEW,
    legal_entity_id: UUID | None = None,
    with_lines: bool = True,
) -> CorrectionSeed:
    with api_context.session_factory.begin() as db:
        vendor = Vendor(
            organization_id=seeded_tenant.organization_one_id,
            name=f"Original correction vendor {uuid4()}",
        )
        replacement_vendor = Vendor(
            organization_id=seeded_tenant.organization_one_id,
            name=f"Replacement correction vendor {uuid4()}",
        )
        db.add_all([vendor, replacement_vendor])
        db.flush()
        invoice = Invoice(
            organization_id=seeded_tenant.organization_one_id,
            legal_entity_id=legal_entity_id,
            vendor_id=vendor.id,
            invoice_number="LEGACY-001",
            invoice_date=date(2026, 1, 1),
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
            supersedes_version_id=None,
            origin="DIRECT_ENTRY",
            vendor_id=vendor.id,
            invoice_number="AUTH-001",
            invoice_date=date(2026, 1, 2),
            currency="INR",
            subtotal=Decimal("100.00"),
            tax=Decimal("18.00"),
            total=Decimal("118.00"),
            source_recorded_at=None,
            created_by_actor_type="HUMAN",
            created_by_user_id=seeded_tenant.user_one_id,
            reason=None,
        )
        db.add(version)
        db.flush()
        if with_lines:
            db.add_all(
                [
                    InvoiceLineVersion(
                        organization_id=seeded_tenant.organization_one_id,
                        invoice_version_id=version.id,
                        line_position=1,
                        description="First line",
                        item_reference="ITEM-1",
                        hsn_sac="9983",
                        quantity=Decimal("2.500000"),
                        unit="EA",
                        unit_price=Decimal("20.000000"),
                        discount_amount=Decimal("1.00"),
                        taxable_amount=Decimal("49.00"),
                        tax_amount=Decimal("8.82"),
                        line_total=Decimal("57.82"),
                    ),
                    InvoiceLineVersion(
                        organization_id=seeded_tenant.organization_one_id,
                        invoice_version_id=version.id,
                        line_position=2,
                        description=None,
                        item_reference=None,
                        hsn_sac=None,
                        quantity=None,
                        unit=None,
                        unit_price=None,
                        discount_amount=None,
                        taxable_amount=None,
                        tax_amount=None,
                        line_total=None,
                    ),
                ]
            )
        invoice.current_version_id = version.id
        return CorrectionSeed(
            invoice_id=invoice.id,
            version_id=version.id,
            vendor_id=vendor.id,
            replacement_vendor_id=replacement_vendor.id,
        )


def _payload(seed: CorrectionSeed) -> dict[str, object]:
    return {
        "vendor_id": str(seed.replacement_vendor_id),
        "invoice_number": "AUTH-002",
        "invoice_date": "2026-02-03",
        "currency": "usd",
        "subtotal": "200.00",
        "tax": "36.00",
        "total": "236.00",
        "reason": "  Corrected during human review  ",
    }


def _headers(seeded_tenant, value: str = '"1"') -> dict[str, str]:
    return {**seeded_tenant.headers_for_one(), "If-Match": value}


def _url(seeded_tenant, invoice_id: UUID) -> str:
    return (
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/review"
    )


def _grant_correction(grant_permissions, seeded_tenant, *extra: str) -> None:
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        P.INVOICE_CORRECT,
        *extra,
    )


def test_correction_appends_complete_version_and_copies_lines(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_invoice(api_context, seeded_tenant)
    _grant_correction(grant_permissions, seeded_tenant, P.INVOICE_READ)

    response = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=_payload(seed),
    )

    assert response.status_code == 200, response.json()
    assert response.headers["etag"] == '"2"'
    payload = response.json()
    assert payload["vendor_id"] == str(seed.replacement_vendor_id)
    assert payload["invoice_number"] == "AUTH-002"
    assert payload["invoice_date"] == "2026-02-03"
    assert payload["currency"] == "USD"
    assert payload["subtotal"] == "200.00"
    assert payload["tax"] == "36.00"
    assert payload["total"] == "236.00"
    assert payload["current_version_number"] == 2
    assert payload["row_version"] == 2
    assert payload["legal_entity_id"] is None

    with api_context.session_factory() as db:
        invoice = db.get(Invoice, seed.invoice_id)
        versions = list(
            db.scalars(
                select(InvoiceVersion)
                .where(InvoiceVersion.invoice_id == seed.invoice_id)
                .order_by(InvoiceVersion.version_number)
            )
        )
        assert len(versions) == 2
        original, corrected = versions
        assert original.id == seed.version_id
        assert original.version_number == 1
        assert original.supersedes_version_id is None
        assert original.vendor_id == seed.vendor_id
        assert original.invoice_number == "AUTH-001"
        assert original.invoice_date == date(2026, 1, 2)
        assert original.currency == "INR"
        assert original.subtotal == Decimal("100.00")
        assert original.tax == Decimal("18.00")
        assert original.total == Decimal("118.00")

        assert corrected.version_number == 2
        assert corrected.supersedes_version_id == original.id
        assert corrected.origin == "HUMAN_CORRECTION"
        assert corrected.created_by_actor_type == "HUMAN"
        assert corrected.created_by_user_id == seeded_tenant.user_one_id
        assert corrected.reason == "Corrected during human review"
        assert corrected.source_recorded_at is None
        assert corrected.vendor_id == seed.replacement_vendor_id
        assert corrected.invoice_number == "AUTH-002"
        assert corrected.invoice_date == date(2026, 2, 3)
        assert corrected.currency == "USD"
        assert corrected.subtotal == Decimal("200.00")
        assert corrected.tax == Decimal("36.00")
        assert corrected.total == Decimal("236.00")

        assert invoice.current_version_id == corrected.id
        assert invoice.row_version == 2
        assert invoice.legal_entity_id is None
        # Compatibility columns deliberately remain stale and non-authoritative.
        assert invoice.vendor_id == seed.vendor_id
        assert invoice.invoice_number == "LEGACY-001"
        assert invoice.invoice_date == date(2026, 1, 1)
        assert invoice.currency == "INR"
        assert invoice.subtotal == Decimal("100.00")
        assert invoice.tax == Decimal("18.00")
        assert invoice.total == Decimal("118.00")

        original_lines = list(
            db.scalars(
                select(InvoiceLineVersion)
                .where(InvoiceLineVersion.invoice_version_id == original.id)
                .order_by(InvoiceLineVersion.line_position)
            )
        )
        corrected_lines = list(
            db.scalars(
                select(InvoiceLineVersion)
                .where(InvoiceLineVersion.invoice_version_id == corrected.id)
                .order_by(InvoiceLineVersion.line_position)
            )
        )
        assert len(original_lines) == len(corrected_lines) == 2
        fields = (
            "line_position", "description", "item_reference", "hsn_sac",
            "quantity", "unit", "unit_price", "discount_amount",
            "taxable_amount", "tax_amount", "line_total",
        )
        for old_line, new_line in zip(original_lines, corrected_lines, strict=True):
            assert new_line.id != old_line.id
            assert new_line.invoice_version_id == corrected.id
            assert tuple(getattr(new_line, field) for field in fields) == tuple(
                getattr(old_line, field) for field in fields
            )

        event = db.scalar(
            select(AuditEvent).where(
                AuditEvent.event_type == "invoice.updated_after_review"
            )
        )
        assert event.actor_user_id == seeded_tenant.user_one_id
        assert event.event_metadata == {
            "previous_version_id": str(original.id),
            "new_version_id": str(corrected.id),
            "previous_version_number": 1,
            "new_version_number": 2,
            "previous_row_version": 1,
            "new_row_version": 2,
            "changed_fields": [
                "currency", "invoice_date", "invoice_number", "subtotal",
                "tax", "total", "vendor_id",
            ],
            "copied_line_count": 2,
            "reason": "Corrected during human review",
            "legal_entity_id": None,
            "actor_type": "HUMAN",
            "authorization": {
                "decision": "ALLOWED",
                "required_permissions": [P.INVOICE_CORRECT.value],
            },
        }

    detail = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{seed.invoice_id}",
        headers=seeded_tenant.headers_for_one(),
    )
    assert detail.status_code == 200
    assert detail.headers["etag"] == '"2"'
    assert detail.json()["invoice_number"] == "AUTH-002"


def test_correction_preserves_zero_line_snapshot(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_invoice(api_context, seeded_tenant, with_lines=False)
    _grant_correction(grant_permissions, seeded_tenant)
    response = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=_payload(seed),
    )
    assert response.status_code == 200
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, seed.invoice_id)
        assert db.scalar(
            select(func.count()).select_from(InvoiceLineVersion).where(
                InvoiceLineVersion.invoice_version_id == invoice.current_version_id
            )
        ) == 0


def test_explicit_nulls_create_complete_nullable_snapshot(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_invoice(api_context, seeded_tenant, with_lines=False)
    _grant_correction(grant_permissions, seeded_tenant)
    body = {
        "vendor_id": str(seed.vendor_id),
        "invoice_number": None,
        "invoice_date": None,
        "currency": None,
        "subtotal": None,
        "tax": None,
        "total": None,
        "reason": "Clear unverified optional facts",
    }
    response = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=body,
    )
    assert response.status_code == 200
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, seed.invoice_id)
        version = db.get(InvoiceVersion, invoice.current_version_id)
        assert version.vendor_id == seed.vendor_id
        assert all(
            getattr(version, field) is None
            for field in (
                "invoice_number", "invoice_date", "currency", "subtotal",
                "tax", "total",
            )
        )


@pytest.mark.parametrize(
    "missing_field",
    ["invoice_number", "invoice_date", "currency", "subtotal", "tax", "total"],
)
def test_omitted_nullable_snapshot_field_is_rejected(
    api_context, seeded_tenant, grant_permissions, missing_field,
):
    seed = _seed_invoice(api_context, seeded_tenant, with_lines=False)
    _grant_correction(grant_permissions, seeded_tenant)
    body = _payload(seed)
    body.pop(missing_field)
    response = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=body,
    )
    assert response.status_code == 422
    with api_context.session_factory() as db:
        assert db.get(Invoice, seed.invoice_id).row_version == 1
        assert db.scalar(
            select(func.count()).select_from(InvoiceVersion).where(
                InvoiceVersion.invoice_id == seed.invoice_id
            )
        ) == 1


def test_unknown_correction_field_is_rejected(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_invoice(api_context, seeded_tenant, with_lines=False)
    _grant_correction(grant_permissions, seeded_tenant)
    body = {**_payload(seed), "legal_entity_id": str(uuid4())}
    response = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=body,
    )
    assert response.status_code == 422


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_correction_requires_a_nonblank_reason(
    api_context, seeded_tenant, grant_permissions, reason,
):
    seed = _seed_invoice(api_context, seeded_tenant, with_lines=False)
    _grant_correction(grant_permissions, seeded_tenant)
    body = _payload(seed)
    if reason is None:
        body.pop("reason")
    else:
        body["reason"] = reason
    response = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=body,
    )
    assert response.status_code == 422
    with api_context.session_factory() as db:
        assert db.get(Invoice, seed.invoice_id).row_version == 1


def test_noop_correction_has_no_durable_effect(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_invoice(api_context, seeded_tenant)
    _grant_correction(grant_permissions, seeded_tenant)
    body = {
        "vendor_id": str(seed.vendor_id),
        "invoice_number": "AUTH-001",
        "invoice_date": "2026-01-02",
        "currency": "INR",
        "subtotal": "100.00",
        "tax": "18.00",
        "total": "118.00",
        "reason": "Nothing actually changed",
    }
    response = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=body,
    )
    assert response.status_code == 409
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, seed.invoice_id)
        assert invoice.current_version_id == seed.version_id
        assert invoice.row_version == 1
        assert db.scalar(select(func.count()).select_from(InvoiceVersion)) == 1
        assert db.scalar(
            select(func.count()).select_from(AuditEvent).where(
                AuditEvent.event_type == "invoice.updated_after_review"
            )
        ) == 0


@pytest.mark.parametrize(
    ("if_match", "expected_status"),
    [
        (None, 428),
        ('W/"1"', 400),
        ("*", 400),
        ("1", 400),
        ('"1", "2"', 400),
        ('""', 400),
        ('"abc"', 400),
        ('"+1"', 400),
        ('"-1"', 400),
        ('"0"', 400),
    ],
)
def test_if_match_contract_rejects_missing_or_unsupported_values(
    api_context, seeded_tenant, grant_permissions, if_match, expected_status,
):
    seed = _seed_invoice(api_context, seeded_tenant, with_lines=False)
    _grant_correction(grant_permissions, seeded_tenant)
    headers = seeded_tenant.headers_for_one()
    if if_match is not None:
        headers = {**headers, "If-Match": if_match}
    response = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=headers,
        json=_payload(seed),
    )
    assert response.status_code == expected_status
    with api_context.session_factory() as db:
        assert db.get(Invoice, seed.invoice_id).row_version == 1


def test_stale_retry_creates_only_one_correction(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_invoice(api_context, seeded_tenant, with_lines=False)
    _grant_correction(grant_permissions, seeded_tenant)
    first = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=_payload(seed),
    )
    retry = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=_payload(seed),
    )
    assert first.status_code == 200
    assert retry.status_code == 412
    with api_context.session_factory() as db:
        assert db.get(Invoice, seed.invoice_id).row_version == 2
        assert db.scalar(
            select(func.count()).select_from(InvoiceVersion).where(
                InvoiceVersion.invoice_id == seed.invoice_id
            )
        ) == 2


def test_missing_current_pointer_is_conflict_without_mutation(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_invoice(api_context, seeded_tenant)
    _grant_correction(grant_permissions, seeded_tenant)
    with api_context.session_factory.begin() as db:
        db.get(Invoice, seed.invoice_id).current_version_id = None
    response = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=_payload(seed),
    )
    assert response.status_code == 409
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, seed.invoice_id)
        assert invoice.current_version_id is None
        assert invoice.row_version == 1
        assert db.scalar(select(func.count()).select_from(InvoiceVersion)) == 1


def test_invalid_vendor_and_status_do_not_create_versions(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_invoice(api_context, seeded_tenant, status=InvoiceStatus.RECEIVED)
    _grant_correction(grant_permissions, seeded_tenant)
    invalid_status = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=_payload(seed),
    )
    assert invalid_status.status_code == 409
    with api_context.session_factory.begin() as db:
        db.get(Invoice, seed.invoice_id).status = InvoiceStatus.NEEDS_REVIEW
    body = _payload(seed)
    body["vendor_id"] = str(uuid4())
    invalid_vendor = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=body,
    )
    assert invalid_vendor.status_code == 404
    with api_context.session_factory() as db:
        assert db.get(Invoice, seed.invoice_id).row_version == 1
        assert db.scalar(select(func.count()).select_from(InvoiceVersion)) == 1


def test_null_legal_entity_uses_transitional_organization_authority(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_invoice(api_context, seeded_tenant, legal_entity_id=None)
    _grant_correction(grant_permissions, seeded_tenant)
    response = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=_payload(seed),
    )
    assert response.status_code == 200
    with api_context.session_factory() as db:
        assert db.get(Invoice, seed.invoice_id).legal_entity_id is None


def test_nonnull_legal_entity_requires_scope_and_audits_denial(
    api_context, seeded_tenant, grant_permissions,
):
    with api_context.session_factory.begin() as db:
        entity = LegalEntity(
            organization_id=seeded_tenant.organization_one_id,
            name="Scoped correction entity",
            status=LegalEntityStatus.ACTIVE,
        )
        db.add(entity)
        db.flush()
        legal_entity_id = entity.id
    seed = _seed_invoice(
        api_context,
        seeded_tenant,
        legal_entity_id=legal_entity_id,
        with_lines=False,
    )
    _grant_correction(grant_permissions, seeded_tenant)

    denied = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=_payload(seed),
    )
    assert denied.status_code == 403
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, seed.invoice_id)
        assert invoice.row_version == 1
        assert invoice.current_version_id == seed.version_id
        denial = db.scalar(
            select(AuditEvent).where(
                AuditEvent.event_type == "authorization.material_denied"
            )
        )
        assert denial.event_metadata["authorization"]["reason"] == (
            "active_legal_entity_scope_required"
        )
        assert denial.event_metadata["attempted_target"] == {
            "entity_type": "invoice",
            "existing_resource_verified": True,
            "entity_id": str(seed.invoice_id),
            "reference_source": "server_verified_resource",
        }

        membership = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.user_id == seeded_tenant.user_one_id,
                OrganizationMembership.organization_id
                == seeded_tenant.organization_one_id,
            )
        )
        db.add(
            MembershipLegalEntityScope(
                organization_id=seeded_tenant.organization_one_id,
                membership_id=membership.id,
                legal_entity_id=legal_entity_id,
            )
        )
        db.commit()

    allowed = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=_payload(seed),
    )
    assert allowed.status_code == 200
    assert allowed.json()["legal_entity_id"] == str(legal_entity_id)


def test_inactive_legal_entity_scope_is_denied_before_authority_state(
    api_context, seeded_tenant, grant_permissions,
):
    with api_context.session_factory.begin() as db:
        entity = LegalEntity(
            organization_id=seeded_tenant.organization_one_id,
            name="Inactive correction entity",
            status=LegalEntityStatus.INACTIVE,
        )
        db.add(entity)
        db.flush()
        membership = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.user_id == seeded_tenant.user_one_id,
                OrganizationMembership.organization_id
                == seeded_tenant.organization_one_id,
            )
        )
        db.add(
            MembershipLegalEntityScope(
                organization_id=seeded_tenant.organization_one_id,
                membership_id=membership.id,
                legal_entity_id=entity.id,
            )
        )
        legal_entity_id = entity.id
    seed = _seed_invoice(
        api_context,
        seeded_tenant,
        legal_entity_id=legal_entity_id,
        with_lines=False,
    )
    _grant_correction(grant_permissions, seeded_tenant)
    with api_context.session_factory.begin() as db:
        db.get(Invoice, seed.invoice_id).current_version_id = None

    response = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers={**seeded_tenant.headers_for_one(), "If-Match": '"999"'},
        json=_payload(seed),
    )
    assert response.status_code == 403
    assert response.json() == {"detail": "Operation is not authorized."}


def test_wrong_tenant_cannot_resolve_invoice(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_invoice(api_context, seeded_tenant, with_lines=False)
    grant_permissions(
        seeded_tenant.user_two_id,
        seeded_tenant.organization_two_id,
        P.INVOICE_CORRECT,
    )
    response = api_context.client.patch(
        f"/api/v1/organizations/{seeded_tenant.organization_two_id}"
        f"/invoices/{seed.invoice_id}/review",
        headers={**seeded_tenant.headers_for_two(), "If-Match": '"1"'},
        json=_payload(seed),
    )
    assert response.status_code == 404


def test_audit_failure_rolls_back_staged_version_lines_pointer_and_row_version(
    api_context, seeded_tenant, grant_permissions, monkeypatch,
):
    seed = _seed_invoice(api_context, seeded_tenant)
    _grant_correction(grant_permissions, seeded_tenant)

    def fail_audit(*args, **kwargs):
        if kwargs.get("event_type") == "invoice.updated_after_review":
            raise RuntimeError("correction audit failed")
        raise AssertionError("Unexpected audit call")

    monkeypatch.setattr(invoice_service, "record_audit_event", fail_audit)
    with pytest.raises(RuntimeError, match="correction audit failed"):
        api_context.client.patch(
            _url(seeded_tenant, seed.invoice_id),
            headers=_headers(seeded_tenant),
            json=_payload(seed),
        )

    with api_context.session_factory() as db:
        invoice = db.get(Invoice, seed.invoice_id)
        assert invoice.current_version_id == seed.version_id
        assert invoice.row_version == 1
        assert db.scalar(
            select(func.count()).select_from(InvoiceVersion).where(
                InvoiceVersion.invoice_id == seed.invoice_id
            )
        ) == 1
        assert db.scalar(
            select(func.count()).select_from(InvoiceLineVersion)
        ) == 2
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_validation_immediately_uses_corrected_version_not_legacy_facts(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_invoice(
        api_context,
        seeded_tenant,
        status=InvoiceStatus.VALIDATION_REQUIRED,
        with_lines=False,
    )
    _grant_correction(grant_permissions, seeded_tenant, P.INVOICE_PROCESS)
    body = {
        "vendor_id": str(seed.vendor_id),
        "invoice_number": None,
        "invoice_date": None,
        "currency": None,
        "subtotal": None,
        "tax": None,
        "total": None,
        "reason": "Clear facts that validation must treat as missing",
    }
    corrected = api_context.client.patch(
        _url(seeded_tenant, seed.invoice_id),
        headers=_headers(seeded_tenant),
        json=body,
    )
    assert corrected.status_code == 200

    validated = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{seed.invoice_id}/validate",
        headers=seeded_tenant.headers_for_one(),
    )
    assert validated.status_code == 200
    assert validated.json()["source_invoice_version_id"] == corrected.json()["current_version_id"]
    assert validated.json()["authority_freshness_state"] == "CURRENT"
    assert validated.json()["freshness_state"] == "RECHECK_REQUIRED"
    failed_codes = {item["code"] for item in validated.json()["failed_checks"]}
    assert {
        "invoice_number_present", "invoice_date_valid", "currency_present",
        "total_present",
    }.issubset(failed_codes)
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, seed.invoice_id)
        assert invoice.invoice_number == "LEGACY-001"
        assert invoice.invoice_date == date(2026, 1, 1)
        assert invoice.currency == "INR"
        assert invoice.total == Decimal("118.00")
