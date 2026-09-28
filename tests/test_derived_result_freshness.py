"""Current-state reads and workflow gates for historical derived results."""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import event

from app.domain.enums import (
    DocumentSecurityStatus,
    DocumentSource,
    ExtractionFieldValueState,
    ExtractionInputIntegrityStatus,
    ExtractionRecordOrigin,
    ExtractionStatus,
    InvoiceStatus,
    LegalEntityStatus,
)
from app.domain.models import (
    Document,
    DocumentLink,
    ExtractionField,
    Invoice,
    InvoiceExtraction,
    InvoiceReconciliation,
    InvoiceValidation,
    InvoiceVersion,
    LegalEntity,
    Vendor,
)
from app.domain.permissions import PermissionCode as P
from app.services.derived_result_freshness import (
    FreshnessState,
    reconciliation_freshness,
    validation_authority_freshness,
    validation_freshness,
)
from app.services.errors import InvalidInvoiceStatusTransition
from app.services.invoice import create_invoice, validate_and_persist_invoice
from app.services.reconciliation import reconcile_invoice
from app.services.workflow import InvoiceWorkflowService


def _invoice(db, tenant, *, vendor=None, number=None):
    if vendor is None:
        vendor = Vendor(organization_id=tenant.organization_one_id, name=f"Vendor {uuid4()}")
        db.add(vendor)
        db.flush()
    invoice = create_invoice(
        db,
        organization_id=tenant.organization_one_id,
        actor_user_id=tenant.user_one_id,
        vendor_id=vendor.id,
        invoice_number=number or f"FRESH-{uuid4()}",
        invoice_date=date(2026, 9, 20),
        currency="INR",
        subtotal=Decimal("100.00"),
        tax=Decimal("18.00"),
        total=Decimal("118.00"),
    )
    return invoice, vendor


def _extraction(db, tenant, invoice):
    document = Document(
        organization_id=tenant.organization_one_id,
        original_filename="freshness.pdf",
        size_bytes=1,
        storage_reference=f"test/{uuid4()}",
        source=DocumentSource.LEGACY_UNKNOWN,
        security_status=DocumentSecurityStatus.UNASSESSED,
    )
    db.add(document)
    db.flush()
    db.add(DocumentLink(
        organization_id=tenant.organization_one_id,
        document_id=document.id,
        invoice_id=invoice.id,
    ))
    db.flush()
    attempt = InvoiceExtraction(
        organization_id=tenant.organization_one_id,
        invoice_id=invoice.id,
        document_id=document.id,
        status=ExtractionStatus.COMPLETED,
        record_origin=ExtractionRecordOrigin.LEGACY_MIGRATED,
        input_integrity_status=ExtractionInputIntegrityStatus.LEGACY_UNKNOWN,
    )
    db.add(attempt)
    db.flush()
    db.add(ExtractionField(
        organization_id=tenant.organization_one_id,
        extraction_id=attempt.id,
        field_name="vendor_name",
        value_state=ExtractionFieldValueState.PRESENT,
        normalized_value_json="Observed vendor",
    ))
    db.flush()
    return attempt


def _run(db, tenant, invoice, extraction, vendor_name, *, source=None, at=None):
    run = InvoiceReconciliation(
        organization_id=tenant.organization_one_id,
        invoice_id=invoice.id,
        extraction_id=extraction.id,
        source_invoice_version_id=source,
        overall_status="match",
        results_json={"vendor_name": {"result": "match", "stored_value": vendor_name}},
        performed_at=at or datetime.now(timezone.utc),
    )
    db.add(run)
    db.flush()
    return run


def _advance_authority(db, tenant, invoice):
    prior = db.get(InvoiceVersion, invoice.current_version_id)
    next_version = InvoiceVersion(
        organization_id=invoice.organization_id,
        invoice_id=invoice.id,
        version_number=prior.version_number + 1,
        supersedes_version_id=prior.id,
        origin="HUMAN_CORRECTION",
        vendor_id=prior.vendor_id,
        invoice_number=prior.invoice_number,
        invoice_date=prior.invoice_date,
        currency=prior.currency,
        subtotal=prior.subtotal,
        tax=prior.tax,
        total=prior.total,
        created_by_actor_type="HUMAN",
        created_by_user_id=tenant.user_one_id,
        reason="Freshness test authority change",
    )
    db.add(next_version)
    db.flush()
    invoice.current_version_id = next_version.id
    invoice.row_version += 1
    db.commit()
    return next_version


def test_freshness_states_do_not_infer_legacy_provenance():
    v1, v2 = uuid4(), uuid4()
    validation = InvoiceValidation(source_invoice_version_id=v1)
    assert validation_authority_freshness(validation, v1) == FreshnessState.CURRENT
    assert validation_freshness(validation, v1) == FreshnessState.RECHECK_REQUIRED
    assert validation_freshness(validation, v2) == FreshnessState.STALE
    validation.source_invoice_version_id = None
    assert validation_freshness(validation, v1) == FreshnessState.UNVERIFIED

    run = InvoiceReconciliation(
        source_invoice_version_id=v1,
        results_json={"vendor_name": {"stored_value": "  Acme  "}},
    )
    assert reconciliation_freshness(run, v1, "Acme") == FreshnessState.CURRENT
    assert reconciliation_freshness(run, v2, "Acme") == FreshnessState.STALE
    assert reconciliation_freshness(run, v1, "Renamed") == FreshnessState.STALE
    run.results_json = {}
    assert reconciliation_freshness(run, v1, "Acme") == FreshnessState.UNVERIFIED
    run.source_invoice_version_id = None
    assert reconciliation_freshness(run, v1, "Acme") == FreshnessState.UNVERIFIED


def test_history_reads_expose_freshness_order_and_tenant_scope(
    api_context, seeded_tenant, grant_permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
        P.INVOICE_PROCESS, P.INVOICE_REVIEW, P.DOCUMENT_READ,
    )
    grant_permissions(
        seeded_tenant.user_two_id, seeded_tenant.organization_two_id,
        P.INVOICE_REVIEW, P.DOCUMENT_READ,
    )
    with api_context.session_factory() as db:
        invoice, vendor = _invoice(db, seeded_tenant)
        extraction = _extraction(db, seeded_tenant, invoice)
        db.add_all([
            InvoiceValidation(
                organization_id=invoice.organization_id, invoice_id=invoice.id,
                source_invoice_version_id=invoice.current_version_id,
                passed_checks=[], failed_checks=[], warnings=[],
            ),
            InvoiceValidation(
                organization_id=invoice.organization_id, invoice_id=invoice.id,
                source_invoice_version_id=None,
                passed_checks=[], failed_checks=[], warnings=[],
            ),
        ])
        at = datetime(2026, 9, 20, tzinfo=timezone.utc)
        first = _run(db, seeded_tenant, invoice, extraction, vendor.name,
                     source=invoice.current_version_id, at=at)
        second = _run(db, seeded_tenant, invoice, extraction, vendor.name,
                      source=None, at=at)
        invoice_id = invoice.id
        version_id = invoice.current_version_id
        ordered_ids = [str(item.id) for item in sorted((first, second), key=lambda x: x.id, reverse=True)]
        db.commit()

    base = f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices/{invoice_id}"
    validations = api_context.client.get(f"{base}/validations", headers=seeded_tenant.headers_for_one())
    assert validations.status_code == 200, validations.json()
    assert {item["freshness_state"] for item in validations.json()} == {
        "RECHECK_REQUIRED", "UNVERIFIED",
    }
    current = next(item for item in validations.json() if item["source_invoice_version_id"] == str(version_id))
    assert current["authority_freshness_state"] == "CURRENT"

    vendor_reads = []
    engine = api_context.session_factory.kw["bind"]

    def count_vendor_reads(_, __, statement, ___, _____, ______):
        if "FROM vendors" in statement or "JOIN vendors" in statement:
            vendor_reads.append(statement)

    event.listen(engine, "before_cursor_execute", count_vendor_reads)
    try:
        reconciliations = api_context.client.get(
            f"{base}/reconciliations", headers=seeded_tenant.headers_for_one()
        )
    finally:
        event.remove(engine, "before_cursor_execute", count_vendor_reads)
    assert reconciliations.status_code == 200, reconciliations.json()
    assert len(vendor_reads) == 1
    assert [item["id"] for item in reconciliations.json()] == ordered_ids
    assert {item["freshness_state"] for item in reconciliations.json()} == {"CURRENT", "UNVERIFIED"}
    next_page = api_context.client.get(
        f"{base}/reconciliations", headers=seeded_tenant.headers_for_one(),
        params={"limit": 1, "offset": 1},
    )
    assert next_page.status_code == 200
    assert [item["id"] for item in next_page.json()] == ordered_ids[1:]

    hidden = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_two_id}/invoices/{invoice_id}/reconciliations",
        headers=seeded_tenant.headers_for_two(),
    )
    assert hidden.status_code == 404
    assert str(version_id) not in hidden.text


def test_reconciliation_post_exposes_server_computed_provenance_and_freshness(
    api_context, seeded_tenant, grant_permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
        P.INVOICE_REVIEW, P.DOCUMENT_READ,
    )
    with api_context.session_factory() as db:
        invoice, _ = _invoice(db, seeded_tenant)
        extraction = _extraction(db, seeded_tenant, invoice)
        invoice_id, extraction_id, version_id = (
            invoice.id, extraction.id, invoice.current_version_id
        )
        db.commit()
    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/reconciliation",
        headers=seeded_tenant.headers_for_one(),
        params={
            "extraction_id": str(extraction_id),
            "source_invoice_version_id": str(uuid4()),
            "freshness_state": "STALE",
        },
    )
    assert response.status_code == 200, response.json()
    assert response.json()["source_invoice_version_id"] == str(version_id)
    assert response.json()["freshness_state"] == "CURRENT"


def test_malformed_legacy_reconciliation_input_reads_as_unverified(
    api_context, seeded_tenant, grant_permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
        P.INVOICE_REVIEW, P.DOCUMENT_READ,
    )
    with api_context.session_factory() as db:
        invoice, vendor = _invoice(db, seeded_tenant)
        extraction = _extraction(db, seeded_tenant, invoice)
        run = _run(db, seeded_tenant, invoice, extraction, vendor.name,
                   source=invoice.current_version_id)
        run.results_json = []
        invoice_id = invoice.id
        db.commit()
    response = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{invoice_id}/reconciliations",
        headers=seeded_tenant.headers_for_one(),
    )
    assert response.status_code == 200, response.json()
    assert response.json()[0]["freshness_state"] == "UNVERIFIED"
    assert response.json()[0]["results"] == []


def test_latest_unverified_run_fails_review_gate(api_context, seeded_tenant):
    with api_context.session_factory() as db:
        invoice, vendor = _invoice(db, seeded_tenant)
        extraction = _extraction(db, seeded_tenant, invoice)
        invoice.status = InvoiceStatus.NEEDS_REVIEW
        first = _run(db, seeded_tenant, invoice, extraction, vendor.name,
                     source=invoice.current_version_id,
                     at=datetime(2026, 9, 20, tzinfo=timezone.utc))
        second = _run(db, seeded_tenant, invoice, extraction, vendor.name,
                      source=None, at=first.performed_at)
        # A later timestamp wins regardless of UUID order.
        second.performed_at = datetime(2026, 9, 21, tzinfo=timezone.utc)
        db.commit()
        with pytest.raises(InvalidInvoiceStatusTransition, match="current reconciliation"):
            InvoiceWorkflowService(db).mark_ready_for_approval(
                organization_id=seeded_tenant.organization_one_id,
                invoice_id=invoice.id,
                actor_user_id=seeded_tenant.user_one_id,
            )
        assert db.get(Invoice, invoice.id).status == InvoiceStatus.NEEDS_REVIEW
        assert db.get(InvoiceReconciliation, first.id).overall_status == "match"


def test_old_version_reconciliation_cannot_satisfy_review_gate(api_context, seeded_tenant):
    with api_context.session_factory() as db:
        invoice, vendor = _invoice(db, seeded_tenant)
        extraction = _extraction(db, seeded_tenant, invoice)
        invoice.status = InvoiceStatus.NEEDS_REVIEW
        old_run = _run(db, seeded_tenant, invoice, extraction, vendor.name,
                       source=invoice.current_version_id)
        db.commit()
        _advance_authority(db, seeded_tenant, invoice)
        assert reconciliation_freshness(
            old_run, invoice.current_version_id, vendor.name
        ) == FreshnessState.STALE
        with pytest.raises(InvalidInvoiceStatusTransition, match="current reconciliation"):
            InvoiceWorkflowService(db).mark_ready_for_approval(
                organization_id=seeded_tenant.organization_one_id,
                invoice_id=invoice.id,
                actor_user_id=seeded_tenant.user_one_id,
            )
        assert db.get(Invoice, invoice.id).status == InvoiceStatus.NEEDS_REVIEW
        assert db.get(InvoiceReconciliation, old_run.id).source_invoice_version_id != invoice.current_version_id


def test_latest_stale_run_does_not_fall_back_to_older_current_run(
    api_context, seeded_tenant,
):
    with api_context.session_factory() as db:
        invoice, vendor = _invoice(db, seeded_tenant)
        extraction = _extraction(db, seeded_tenant, invoice)
        invoice.status = InvoiceStatus.NEEDS_REVIEW
        old_version_id = invoice.current_version_id
        db.commit()
        _advance_authority(db, seeded_tenant, invoice)
        current_run = _run(
            db, seeded_tenant, invoice, extraction, vendor.name,
            source=invoice.current_version_id,
            at=datetime(2026, 9, 20, tzinfo=timezone.utc),
        )
        stale_run = _run(
            db, seeded_tenant, invoice, extraction, vendor.name,
            source=old_version_id,
            at=datetime(2026, 9, 21, tzinfo=timezone.utc),
        )
        db.commit()
        assert reconciliation_freshness(
            current_run, invoice.current_version_id, vendor.name
        ) == FreshnessState.CURRENT
        assert reconciliation_freshness(
            stale_run, invoice.current_version_id, vendor.name
        ) == FreshnessState.STALE
        with pytest.raises(InvalidInvoiceStatusTransition, match="current reconciliation"):
            InvoiceWorkflowService(db).mark_ready_for_approval(
                organization_id=seeded_tenant.organization_one_id,
                invoice_id=invoice.id,
                actor_user_id=seeded_tenant.user_one_id,
            )
        assert db.get(InvoiceReconciliation, current_run.id) is not None
        assert db.get(InvoiceReconciliation, stale_run.id) is not None


def test_reconciliation_finishing_after_authority_change_remains_historical(
    api_context, seeded_tenant, monkeypatch,
):
    import app.services.reconciliation as reconciliation_service

    with api_context.session_factory() as db:
        invoice, vendor = _invoice(db, seeded_tenant)
        extraction = _extraction(db, seeded_tenant, invoice)
        invoice.status = InvoiceStatus.NEEDS_REVIEW
        old_version_id = invoice.current_version_id
        db.commit()
        original_mapping = reconciliation_service.candidate_mapping

        def move_authority_during_run(attempt):
            mapping = original_mapping(attempt)
            _advance_authority(db, seeded_tenant, invoice)
            return mapping

        monkeypatch.setattr(
            reconciliation_service, "candidate_mapping", move_authority_during_run
        )
        run, _ = reconcile_invoice(
            db,
            organization_id=seeded_tenant.organization_one_id,
            invoice_id=invoice.id,
            extraction_id=extraction.id,
        )
        db.commit()
        assert run.source_invoice_version_id == old_version_id
        assert run.source_invoice_version_id != invoice.current_version_id
        assert reconciliation_freshness(
            run, invoice.current_version_id, vendor.name
        ) == FreshnessState.STALE
        with pytest.raises(InvalidInvoiceStatusTransition, match="current reconciliation"):
            InvoiceWorkflowService(db).mark_ready_for_approval(
                organization_id=seeded_tenant.organization_one_id,
                invoice_id=invoice.id,
                actor_user_id=seeded_tenant.user_one_id,
            )
        assert db.get(InvoiceReconciliation, run.id) is not None


def test_vendor_rename_makes_history_stale_without_mutating_run(
    api_context, seeded_tenant, grant_permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
        P.INVOICE_REVIEW, P.DOCUMENT_READ,
    )
    with api_context.session_factory() as db:
        invoice, vendor = _invoice(db, seeded_tenant)
        extraction = _extraction(db, seeded_tenant, invoice)
        invoice.status = InvoiceStatus.NEEDS_REVIEW
        run = _run(db, seeded_tenant, invoice, extraction, vendor.name,
                   source=invoice.current_version_id)
        invoice_id, run_id, observed = invoice.id, run.id, vendor.name
        db.commit()
    base = f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices/{invoice_id}"
    before = api_context.client.get(f"{base}/reconciliations", headers=seeded_tenant.headers_for_one())
    assert before.status_code == 200
    assert before.json()[0]["freshness_state"] == "CURRENT"
    with api_context.session_factory.begin() as db:
        db.get(Vendor, vendor.id).name = f"Renamed {uuid4()}"
    after = api_context.client.get(f"{base}/reconciliations", headers=seeded_tenant.headers_for_one())
    assert after.status_code == 200
    assert after.json()[0]["freshness_state"] == "STALE"
    with api_context.session_factory() as db:
        saved = db.get(InvoiceReconciliation, run_id)
        assert saved.results_json["vendor_name"]["stored_value"] == observed
        with pytest.raises(InvalidInvoiceStatusTransition, match="current reconciliation"):
            InvoiceWorkflowService(db).mark_ready_for_approval(
                organization_id=seeded_tenant.organization_one_id,
                invoice_id=invoice_id,
                actor_user_id=seeded_tenant.user_one_id,
            )


def test_duplicate_clearance_is_rerun_at_ready_gate(api_context, seeded_tenant):
    with api_context.session_factory() as db:
        invoice, vendor = _invoice(db, seeded_tenant, number="DUP-RECHECK")
        old, result = validate_and_persist_invoice(
            db, organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id, invoice_id=invoice.id,
        )
        assert result.is_valid
        assert validation_freshness(old, invoice.current_version_id) == FreshnessState.RECHECK_REQUIRED
        _invoice(db, seeded_tenant, vendor=vendor, number="DUP-RECHECK")
        with pytest.raises(InvalidInvoiceStatusTransition, match="current validation failed"):
            InvoiceWorkflowService(db).mark_ready_for_approval(
                organization_id=seeded_tenant.organization_one_id,
                invoice_id=invoice.id,
                actor_user_id=seeded_tenant.user_one_id,
            )
        assert db.get(Invoice, invoice.id).status == InvoiceStatus.VALIDATED


def test_ready_gate_rejects_version_moving_during_validation(
    api_context, seeded_tenant, monkeypatch,
):
    import app.services.workflow as workflow_service

    with api_context.session_factory() as db:
        invoice, _ = _invoice(db, seeded_tenant)
        old, result = validate_and_persist_invoice(
            db, organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id, invoice_id=invoice.id,
        )
        assert result.is_valid
        original_validate = workflow_service.validate_invoice

        def authority_moves_after_evaluation(session, subject, version):
            checked = original_validate(session, subject, version)
            _advance_authority(session, seeded_tenant, subject)
            return checked

        monkeypatch.setattr(workflow_service, "validate_invoice", authority_moves_after_evaluation)
        with pytest.raises(InvalidInvoiceStatusTransition, match="authority changed"):
            InvoiceWorkflowService(db).mark_ready_for_approval(
                organization_id=seeded_tenant.organization_one_id,
                invoice_id=invoice.id,
                actor_user_id=seeded_tenant.user_one_id,
            )
        assert db.get(Invoice, invoice.id).status == InvoiceStatus.VALIDATED
        assert validation_freshness(old, invoice.current_version_id) == FreshnessState.STALE


def test_history_read_respects_legal_entity_scope(
    api_context, seeded_tenant, grant_permissions,
):
    grant_permissions(
        seeded_tenant.user_one_id, seeded_tenant.organization_one_id,
        P.INVOICE_PROCESS, P.INVOICE_REVIEW, P.DOCUMENT_READ,
    )
    with api_context.session_factory() as db:
        invoice, _ = _invoice(db, seeded_tenant)
        entity = LegalEntity(organization_id=seeded_tenant.organization_one_id,
                             name=f"Scoped {uuid4()}", status=LegalEntityStatus.ACTIVE)
        db.add(entity)
        db.flush()
        invoice.legal_entity_id = entity.id
        db.commit()
        invoice_id = invoice.id
    base = f"/api/v1/organizations/{seeded_tenant.organization_one_id}/invoices/{invoice_id}"
    for path in ("validations", "reconciliations"):
        response = api_context.client.get(f"{base}/{path}", headers=seeded_tenant.headers_for_one())
        assert response.status_code == 403
