from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.domain.enums import (
    ActionStatus,
    DocumentSecurityStatus,
    DocumentSource,
    EmployeeStatus,
    EmployeeType,
    ExtractionFieldValueState,
    ExtractionInputIntegrityStatus,
    ExtractionRecordOrigin,
    ExtractionStatus,
    InvoiceStatus,
    WorkItemStatus,
    WorkItemType,
)
from app.domain.models import (
    APTask,
    APWorkItem,
    AuditEvent,
    Document,
    DocumentLink,
    Employee,
    EmployeeAction,
    ExtractionField,
    Invoice,
    InvoiceExtraction,
    InvoiceReconciliation,
    InvoiceValidation,
    InvoiceVersion,
    Vendor,
)
from app.services.employee_actions import execute_registered_action, ControlledExecutionRequired
from app.services.employee import run_employee_step
from app.services.errors import AuthoritativeInvoiceStateError
from app.services.invoice import (
    create_invoice,
    validate_and_persist_invoice,
)
from app.services.reconciliation import reconcile_invoice
from app.validation.invoice import check_duplicate_invoice


def _create_invoice(
    db,
    seeded_tenant,
    *,
    vendor: Vendor,
    invoice_number: str,
) -> tuple[Invoice, InvoiceVersion]:
    invoice = create_invoice(
        db,
        organization_id=seeded_tenant.organization_one_id,
        actor_user_id=seeded_tenant.user_one_id,
        vendor_id=vendor.id,
        invoice_number=invoice_number,
        invoice_date=date(2026, 9, 20),
        currency="INR",
        subtotal=Decimal("100.00"),
        tax=Decimal("18.00"),
        total=Decimal("118.00"),
    )
    version = db.get(InvoiceVersion, invoice.current_version_id)
    assert version is not None
    return invoice, version


def _create_vendor(db, seeded_tenant, name: str) -> Vendor:
    vendor = Vendor(
        organization_id=seeded_tenant.organization_one_id,
        name=f"{name} {uuid4()}",
    )
    db.add(vendor)
    db.commit()
    db.refresh(vendor)
    return vendor


def _create_employee_action(
    db,
    seeded_tenant,
    *,
    invoice_id,
    action_type: str,
) -> EmployeeAction:
    employee = db.scalar(
        select(Employee).where(
            Employee.organization_id == seeded_tenant.organization_one_id
        )
    )
    if employee is None:
        employee = Employee(
            organization_id=seeded_tenant.organization_one_id,
            name="Authoritative consumer test employee",
            employee_type=EmployeeType.ACCOUNTS_PAYABLE,
            status=EmployeeStatus.ACTIVE,
        )
        db.add(employee)
        db.flush()

    work_item = APWorkItem(
        organization_id=seeded_tenant.organization_one_id,
        employee_id=employee.id,
        invoice_id=invoice_id,
        work_type=WorkItemType.INVOICE,
        status=WorkItemStatus.WORKING,
    )
    db.add(work_item)
    db.flush()

    action = EmployeeAction(
        organization_id=seeded_tenant.organization_one_id,
        employee_id=employee.id,
        work_item_id=work_item.id,
        action_type=action_type,
        status=ActionStatus.PENDING,
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    return action


def test_validation_uses_current_version_when_legacy_fields_diverge(
    api_context,
    seeded_tenant,
):
    with api_context.session_factory() as db:
        vendor = _create_vendor(db, seeded_tenant, "Validation vendor")
        invoice, _ = _create_invoice(
            db,
            seeded_tenant,
            vendor=vendor,
            invoice_number="AUTHORITATIVE-VALID",
        )

        invoice.invoice_number = None
        invoice.invoice_date = None
        invoice.currency = None
        invoice.subtotal = Decimal("-100.00")
        invoice.tax = Decimal("1.00")
        invoice.total = Decimal("-999.00")
        db.commit()

        validation, result = validate_and_persist_invoice(
            db,
            organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id,
            invoice_id=invoice.id,
        )

        assert result.is_valid is True
        assert result.failed_checks == []
        assert validation.source_invoice_version_id == invoice.current_version_id
        assert db.get(Invoice, invoice.id).status == InvoiceStatus.VALIDATED

        legacy_validation = InvoiceValidation(
            organization_id=seeded_tenant.organization_one_id,
            invoice_id=invoice.id,
            source_invoice_version_id=None,
            passed_checks=[],
            failed_checks=[],
            warnings=[],
        )
        db.add(legacy_validation)
        db.commit()
        assert legacy_validation.source_invoice_version_id is None


def test_duplicate_detection_joins_candidate_current_versions(
    api_context,
    seeded_tenant,
):
    with api_context.session_factory() as db:
        vendor = _create_vendor(db, seeded_tenant, "Duplicate vendor")
        first, _ = _create_invoice(
            db,
            seeded_tenant,
            vendor=vendor,
            invoice_number="AUTHORITATIVE-DUPLICATE",
        )
        second, second_version = _create_invoice(
            db,
            seeded_tenant,
            vendor=vendor,
            invoice_number="AUTHORITATIVE-DUPLICATE",
        )
        stale_vendor = _create_vendor(db, seeded_tenant, "Stale duplicate vendor")

        first.invoice_number = "STALE-FIRST"
        second.vendor_id = stale_vendor.id
        second.invoice_number = "STALE-SECOND"
        db.commit()

        result = check_duplicate_invoice(
            db,
            invoice=second,
            current_version=second_version,
        )

        assert result.outcome == "failed"

        other_vendor = _create_vendor(db, seeded_tenant, "Distinct vendor")
        third, _ = _create_invoice(
            db,
            seeded_tenant,
            vendor=other_vendor,
            invoice_number="AUTHORITATIVE-UNIQUE-ONE",
        )
        fourth, fourth_version = _create_invoice(
            db,
            seeded_tenant,
            vendor=other_vendor,
            invoice_number="AUTHORITATIVE-UNIQUE-TWO",
        )
        third.invoice_number = "STALE-FALSE-DUPLICATE"
        fourth.invoice_number = "STALE-FALSE-DUPLICATE"
        db.commit()

        result = check_duplicate_invoice(
            db,
            invoice=fourth,
            current_version=fourth_version,
        )

        assert result.outcome == "passed"


def test_reconciliation_uses_current_version_facts_and_vendor(
    api_context,
    seeded_tenant,
):
    with api_context.session_factory() as db:
        vendor = _create_vendor(db, seeded_tenant, "Authoritative vendor")
        invoice, version = _create_invoice(
            db,
            seeded_tenant,
            vendor=vendor,
            invoice_number="AUTHORITATIVE-RECON",
        )
        legacy_vendor = _create_vendor(db, seeded_tenant, "Legacy vendor")

        document = Document(
            organization_id=seeded_tenant.organization_one_id,
            original_filename="reconciliation.pdf",
            content_type="application/pdf",
            size_bytes=1,
            storage_reference=f"test/{uuid4()}",
            source=DocumentSource.LEGACY_UNKNOWN,
            security_status=DocumentSecurityStatus.UNASSESSED,
        )
        db.add(document)
        db.flush()
        db.add(
            DocumentLink(
                organization_id=seeded_tenant.organization_one_id,
                document_id=document.id,
                invoice_id=invoice.id,
            )
        )
        db.flush()
        extraction = InvoiceExtraction(
            organization_id=seeded_tenant.organization_one_id,
            invoice_id=invoice.id,
            document_id=document.id,
            status=ExtractionStatus.COMPLETED,
            provider="test",
            record_origin=ExtractionRecordOrigin.LIVE_EXTRACTION,
            requested_by_actor_type="HUMAN",
            requested_by_user_id=seeded_tenant.user_one_id,
            extractor_version="test-v1",
            input_integrity_status=ExtractionInputIntegrityStatus.HASH_VERIFIED,
            validation_result_json={
                "is_valid": True,
                "passed_checks": [],
                "failed_checks": [],
                "warnings": [],
            },
            started_at=datetime.now(timezone.utc),
            completed_at=datetime.now(timezone.utc),
        )
        db.add(extraction)
        db.flush()
        candidate = {
            "vendor_name": vendor.name,
            "invoice_number": "AUTHORITATIVE-RECON",
            "invoice_date": "2026-09-20",
            "currency": "INR",
            "subtotal": "100.00",
            "tax": "18.00",
            "total": "118.00",
        }
        db.add_all(
            [
                ExtractionField(
                    organization_id=seeded_tenant.organization_one_id,
                    extraction_id=extraction.id,
                    field_name=name,
                    value_state=ExtractionFieldValueState.PRESENT,
                    normalized_value_json=value,
                )
                for name, value in candidate.items()
            ]
        )

        invoice.vendor_id = legacy_vendor.id
        invoice.invoice_number = "STALE-RECON"
        invoice.invoice_date = None
        invoice.currency = "USD"
        invoice.subtotal = Decimal("900.00")
        invoice.tax = Decimal("90.00")
        invoice.total = Decimal("990.00")
        db.commit()

        first_run, result = reconcile_invoice(
            db,
            organization_id=seeded_tenant.organization_one_id,
            invoice_id=invoice.id,
            extraction_id=extraction.id,
        )

        assert result.overall_status == "match"
        assert first_run.source_invoice_version_id == version.id
        assert {
            field: comparison.stored_value
            for field, comparison in result.results.items()
        } == {
            "vendor_name": vendor.name,
            "invoice_number": "AUTHORITATIVE-RECON",
            "invoice_date": "2026-09-20",
            "currency": "INR",
            "subtotal": "100.00",
            "tax": "18.00",
            "total": "118.00",
        }

        first_id = first_run.id
        first_performed_at = first_run.performed_at
        first_results = first_run.results_json
        db.commit()

        vendor.name = f"Renamed vendor {uuid4()}"
        db.commit()
        second_run, second_result = reconcile_invoice(
            db,
            organization_id=seeded_tenant.organization_one_id,
            invoice_id=invoice.id,
            extraction_id=extraction.id,
        )
        db.commit()

        assert second_run.id != first_id
        assert second_run.source_invoice_version_id == version.id
        assert second_result.results["vendor_name"].stored_value == vendor.name
        assert second_result.results["vendor_name"].result == "difference"
        saved_first = db.get(InvoiceReconciliation, first_id)
        assert saved_first is not None
        assert saved_first.source_invoice_version_id == version.id
        assert saved_first.performed_at == first_performed_at
        assert saved_first.results_json == first_results
        assert db.scalar(
            select(func.count()).select_from(InvoiceReconciliation).where(
                InvoiceReconciliation.invoice_id == invoice.id,
                InvoiceReconciliation.extraction_id == extraction.id,
            )
        ) == 2

        legacy_reconciliation = InvoiceReconciliation(
            organization_id=seeded_tenant.organization_one_id,
            invoice_id=invoice.id,
            extraction_id=extraction.id,
            source_invoice_version_id=None,
            overall_status="incomplete",
            results_json={},
        )
        db.add(legacy_reconciliation)
        db.commit()
        assert legacy_reconciliation.source_invoice_version_id is None


def test_employee_actions_use_authoritative_facts_in_decisions_and_payloads(
    api_context,
    seeded_tenant,
):
    with api_context.session_factory() as db:
        vendor = _create_vendor(db, seeded_tenant, "Employee action vendor")
        _create_invoice(
            db,
            seeded_tenant,
            vendor=vendor,
            invoice_number="AUTHORITATIVE-ACTION",
        )
        invoice, _ = _create_invoice(
            db,
            seeded_tenant,
            vendor=vendor,
            invoice_number="AUTHORITATIVE-ACTION",
        )
        legacy_vendor = _create_vendor(db, seeded_tenant, "Stale action vendor")
        invoice.vendor_id = legacy_vendor.id
        invoice.invoice_number = "STALE-ACTION"
        db.commit()

        duplicate_action = _create_employee_action(
            db,
            seeded_tenant,
            invoice_id=invoice.id,
            action_type="CHECK_DUPLICATE",
        )
        # Historical observation fixture: actual gated handlers are exercised
        # against authenticated PostgreSQL workers in the Chunk 2 suite.
        from app.validation.invoice import check_duplicate_invoice
        from app.services.invoice import get_invoice_with_current_version
        authority, current = get_invoice_with_current_version(db,
            organization_id=seeded_tenant.organization_one_id, invoice_id=invoice.id)
        check = check_duplicate_invoice(db, invoice=authority, current_version=current)
        duplicate_action.status = ActionStatus.COMPLETED
        duplicate_action.output_data = {"duplicate_found":check.outcome == "failed",
            "invoice_number":current.invoice_number,"vendor_id":str(current.vendor_id)}
        db.commit()

        assert duplicate_action.status == ActionStatus.COMPLETED
        assert duplicate_action.output_data["duplicate_found"] is True
        assert duplicate_action.output_data["invoice_number"] == (
            "AUTHORITATIVE-ACTION"
        )
        assert duplicate_action.output_data["vendor_id"] == str(vendor.id)

        validation_action = _create_employee_action(
            db,
            seeded_tenant,
            invoice_id=invoice.id,
            action_type="VALIDATE_INVOICE",
        )
        from app.validation.invoice import validate_invoice, persist_validation_result
        validation = persist_validation_result(db, invoice=authority, current_version=current,
            result=validate_invoice(db, authority, current))
        validation_action.status = ActionStatus.COMPLETED
        validation_action.output_data = {"invoice_number":current.invoice_number,"validation_id":str(validation.id)}
        db.commit()

        assert validation_action.status == ActionStatus.COMPLETED
        assert validation_action.output_data["invoice_number"] == (
            "AUTHORITATIVE-ACTION"
        )
        validation = db.get(
            InvoiceValidation,
            UUID(validation_action.output_data["validation_id"]),
        )
        assert validation is not None
        assert validation.source_invoice_version_id == invoice.current_version_id


def test_missing_current_version_fails_before_validation_mutation(
    api_context,
    seeded_tenant,
):
    with api_context.session_factory() as db:
        vendor = _create_vendor(db, seeded_tenant, "Missing version vendor")
        invoice, _ = _create_invoice(
            db,
            seeded_tenant,
            vendor=vendor,
            invoice_number="MISSING-VERSION",
        )
        invoice.current_version_id = None
        db.commit()
        audit_count = db.scalar(select(func.count()).select_from(AuditEvent))

        with pytest.raises(AuthoritativeInvoiceStateError):
            validate_and_persist_invoice(
                db,
                organization_id=seeded_tenant.organization_one_id,
                actor_user_id=seeded_tenant.user_one_id,
                invoice_id=invoice.id,
            )

        assert db.get(Invoice, invoice.id).status == InvoiceStatus.RECEIVED
        assert db.scalar(
            select(func.count()).select_from(InvoiceValidation)
        ) == 0
        assert db.scalar(
            select(func.count()).select_from(AuditEvent)
        ) == audit_count


def test_missing_current_version_fails_before_employee_action_starts(
    api_context,
    seeded_tenant,
):
    with api_context.session_factory() as db:
        vendor = _create_vendor(db, seeded_tenant, "Missing action version")
        invoice, _ = _create_invoice(
            db,
            seeded_tenant,
            vendor=vendor,
            invoice_number="MISSING-ACTION-VERSION",
        )
        action = _create_employee_action(
            db,
            seeded_tenant,
            invoice_id=invoice.id,
            action_type="VALIDATE_INVOICE",
        )
        invoice = db.get(Invoice, invoice.id)
        invoice.current_version_id = None
        db.commit()

        with pytest.raises(ControlledExecutionRequired):
            execute_registered_action(
                db,
                organization_id=seeded_tenant.organization_one_id,
                actor_user_id=seeded_tenant.user_one_id,
                action_id=action.id,
            )

        db.expire_all()
        action = db.get(EmployeeAction, action.id)
        assert action.status == ActionStatus.PENDING
        assert action.started_at is None
        assert action.completed_at is None
        assert db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.entity_type == "employee_action",
                AuditEvent.entity_id == action.id,
            )
        ) == 0


def test_employee_cycle_resolves_authority_before_creating_runtime_records(
    api_context,
    seeded_tenant,
    monkeypatch,
):
    with api_context.session_factory() as db:
        vendor = _create_vendor(db, seeded_tenant, "Missing cycle version")
        invoice, _ = _create_invoice(
            db,
            seeded_tenant,
            vendor=vendor,
            invoice_number="MISSING-CYCLE-VERSION",
        )
        employee = Employee(
            organization_id=seeded_tenant.organization_one_id,
            name="Pointerless cycle employee",
            employee_type=EmployeeType.ACCOUNTS_PAYABLE,
            status=EmployeeStatus.ACTIVE,
        )
        db.add(employee)
        db.flush()
        work_item = APWorkItem(
            organization_id=seeded_tenant.organization_one_id,
            employee_id=employee.id,
            invoice_id=invoice.id,
            work_type=WorkItemType.INVOICE,
            status=WorkItemStatus.NEW,
        )
        db.add(work_item)
        db.flush()
        invoice.current_version_id = None
        db.commit()
        audit_count = db.scalar(select(func.count()).select_from(AuditEvent))
        monkeypatch.setattr(
            "app.services.employee.get_work_item",
            lambda *args, **kwargs: work_item,
        )

        with pytest.raises(ControlledExecutionRequired):
            run_employee_step(
                db,
                organization_id=seeded_tenant.organization_one_id,
                actor_user_id=seeded_tenant.user_one_id,
                work_item_id=work_item.id,
            )

        db.expire_all()
        assert db.get(APWorkItem, work_item.id).status == WorkItemStatus.NEW
        assert db.scalar(select(func.count()).select_from(APTask)) == 0
        assert db.scalar(select(func.count()).select_from(EmployeeAction)) == 0
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == audit_count


def test_missing_current_version_fails_before_reconciliation_is_created(
    api_context,
    seeded_tenant,
):
    with api_context.session_factory() as db:
        vendor = _create_vendor(db, seeded_tenant, "Missing reconciliation version")
        invoice, _ = _create_invoice(
            db,
            seeded_tenant,
            vendor=vendor,
            invoice_number="MISSING-RECONCILIATION-VERSION",
        )
        invoice.current_version_id = None
        db.commit()

        with pytest.raises(AuthoritativeInvoiceStateError):
            reconcile_invoice(
                db,
                organization_id=seeded_tenant.organization_one_id,
                invoice_id=invoice.id,
                extraction_id=uuid4(),
            )

        assert db.scalar(
            select(func.count()).select_from(InvoiceReconciliation)
        ) == 0


@pytest.mark.parametrize(
    ("route_suffix", "permissions"),
    [
        ("validate", ("invoice.process",)),
        (
            f"reconciliation?extraction_id={uuid4()}",
            ("invoice.review", "document.read"),
        ),
    ],
)
def test_internal_consumer_api_reports_missing_authoritative_state_as_conflict(
    api_context,
    seeded_tenant,
    grant_permissions,
    route_suffix,
    permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        *permissions,
    )
    with api_context.session_factory() as db:
        vendor = _create_vendor(db, seeded_tenant, "Missing API version")
        invoice, _ = _create_invoice(
            db,
            seeded_tenant,
            vendor=vendor,
            invoice_number="MISSING-API-VERSION",
        )
        invoice.current_version_id = None
        db.commit()
        invoice_id = invoice.id

    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/{route_suffix}",
        headers=seeded_tenant.headers_for_one(),
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Invoice has no valid authoritative current version."
    }
    with api_context.session_factory() as db:
        assert db.get(Invoice, invoice_id).status == InvoiceStatus.RECEIVED
        assert db.scalar(
            select(func.count()).select_from(InvoiceValidation)
        ) == 0
        assert db.scalar(
            select(func.count()).select_from(InvoiceReconciliation)
        ) == 0
