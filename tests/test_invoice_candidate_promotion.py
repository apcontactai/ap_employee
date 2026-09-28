from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

import app.services.invoice as invoice_service
from app.domain.enums import (
    ActionStatus,
    DocumentSecurityStatus,
    DocumentSource,
    ExtractionFailureStage,
    ExtractionFieldValueState,
    ExtractionInputIntegrityStatus,
    ExtractionRecordOrigin,
    ExtractionStatus,
    InvoiceStatus,
    LegalEntityStatus,
    EmployeeStatus,
    EmployeeType,
    WorkItemStatus,
    WorkItemType,
)
from app.domain.models import (
    APWorkItem,
    AuditEvent,
    Document,
    DocumentLink,
    Employee,
    EmployeeAction,
    ExtractionField,
    Invoice,
    InvoiceExtraction,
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


def test_promotion_immediately_stales_prior_validation(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_promotion(api_context, seeded_tenant)
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ, P.INVOICE_PROCESS)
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
    response = _promote(api_context, seeded_tenant, seed)
    assert response.status_code == 200, response.json()
    with api_context.session_factory() as db:
        old = db.get(InvoiceValidation, old_id)
        invoice = db.get(Invoice, seed.invoice_id)
        assert old.source_invoice_version_id == seed.version_id
        assert validation_freshness(old, invoice.current_version_id) == FreshnessState.STALE


def test_promotion_replans_completed_employee_validation(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_promotion(api_context, seeded_tenant)
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    with api_context.session_factory.begin() as db:
        employee = Employee(
            organization_id=seeded_tenant.organization_one_id,
            name="Promotion freshness employee",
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
        validation = InvoiceValidation(
            organization_id=seeded_tenant.organization_one_id,
            invoice_id=seed.invoice_id,
            source_invoice_version_id=seed.version_id,
            passed_checks=[], failed_checks=[], warnings=[],
        )
        db.add(validation)
        db.flush()
        action = EmployeeAction(
            organization_id=seeded_tenant.organization_one_id,
            employee_id=employee.id, work_item_id=work_item.id,
            action_type="VALIDATE_INVOICE", status=ActionStatus.COMPLETED,
            output_data={
                "invoice_id": str(seed.invoice_id),
                "source_invoice_version_id": str(seed.version_id),
                "validation_id": str(validation.id), "is_valid": True,
            },
        )
        db.add(action)
        db.flush()
        action_id, work_item_id = action.id, work_item.id
    response = _promote(api_context, seeded_tenant, seed)
    assert response.status_code == 200, response.json()
    with api_context.session_factory() as db:
        action = db.get(EmployeeAction, action_id)
        assert not current_invoice_action_proof(db, action=action)
        planned = plan_next_action(
            db, organization_id=seeded_tenant.organization_one_id,
            work_item_id=work_item_id,
        )
        assert planned.action_type == "CHECK_DUPLICATE"
        assert action.output_data["source_invoice_version_id"] == str(seed.version_id)


@dataclass(frozen=True)
class PromotionSeed:
    invoice_id: UUID
    version_id: UUID
    extraction_id: UUID
    document_id: UUID
    vendor_id: UUID


def _candidate_values(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "vendor_name": "Observed supplier",
        "invoice_number": "PROMOTED-002",
        "invoice_date": "2026-03-04",
        "currency": "usd",
        "subtotal": "200.00",
        "tax": "36.00",
        "total": "236.00",
    }
    values.update(overrides)
    return values


def _seed_promotion(
    api_context,
    seeded_tenant,
    *,
    status: InvoiceStatus = InvoiceStatus.NEEDS_REVIEW,
    legal_entity_id: UUID | None = None,
    fields: dict[str, object] | None = None,
    field_states: dict[str, ExtractionFieldValueState] | None = None,
    record_origin: ExtractionRecordOrigin = ExtractionRecordOrigin.LIVE_EXTRACTION,
    extraction_status: ExtractionStatus = ExtractionStatus.COMPLETED,
    integrity: ExtractionInputIntegrityStatus = ExtractionInputIntegrityStatus.HASH_VERIFIED,
    with_line: bool = True,
) -> PromotionSeed:
    values = fields or _candidate_values()
    states = field_states or {}
    with api_context.session_factory.begin() as db:
        vendor = Vendor(
            organization_id=seeded_tenant.organization_one_id,
            name=f"Promotion vendor {uuid4()}",
        )
        db.add(vendor)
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
        if with_line:
            db.add(
                InvoiceLineVersion(
                    organization_id=seeded_tenant.organization_one_id,
                    invoice_version_id=version.id,
                    line_position=1,
                    description="Existing authoritative line",
                    item_reference="LINE-1",
                    hsn_sac=None,
                    quantity=Decimal("2.500000"),
                    unit="EA",
                    unit_price=Decimal("40.000000"),
                    discount_amount=None,
                    taxable_amount=Decimal("100.00"),
                    tax_amount=Decimal("18.00"),
                    line_total=Decimal("118.00"),
                )
            )
        invoice.current_version_id = version.id

        document = Document(
            organization_id=seeded_tenant.organization_one_id,
            original_filename="promotion.pdf",
            content_type="application/pdf",
            size_bytes=7,
            storage_reference=f"promotion/{uuid4()}",
            content_sha256="a" * 64,
            source=DocumentSource.MANUAL_UPLOAD,
            security_status=DocumentSecurityStatus.UNASSESSED,
            created_by_actor_type="HUMAN",
            created_by_user_id=seeded_tenant.user_one_id,
        )
        db.add(document)
        db.flush()
        db.add(
            DocumentLink(
                organization_id=seeded_tenant.organization_one_id,
                document_id=document.id,
                invoice_id=invoice.id,
                created_by_actor_type="HUMAN",
                created_by_user_id=seeded_tenant.user_one_id,
            )
        )
        db.flush()
        now = datetime.now(timezone.utc)
        extraction = InvoiceExtraction(
            organization_id=seeded_tenant.organization_one_id,
            invoice_id=invoice.id,
            document_id=document.id,
            status=extraction_status,
            provider="fake",
            model_name="fake-v1",
            record_origin=record_origin,
            requested_by_actor_type=(
                "HUMAN" if record_origin == ExtractionRecordOrigin.LIVE_EXTRACTION else None
            ),
            requested_by_user_id=(
                seeded_tenant.user_one_id
                if record_origin == ExtractionRecordOrigin.LIVE_EXTRACTION
                else None
            ),
            extractor_version=(
                "invoice-header-v1"
                if record_origin == ExtractionRecordOrigin.LIVE_EXTRACTION
                else None
            ),
            input_integrity_status=integrity,
            provider_metadata_json={"provider": "fake"},
            validation_result_json=(
                {"is_valid": True}
                if extraction_status == ExtractionStatus.COMPLETED
                else None
            ),
            failure_stage=(
                ExtractionFailureStage.PROVIDER
                if extraction_status == ExtractionStatus.FAILED
                else None
            ),
            failure_code=(
                "provider_failure"
                if extraction_status == ExtractionStatus.FAILED
                else None
            ),
            failure_message=(
                "Invoice extraction failed."
                if extraction_status == ExtractionStatus.FAILED
                else None
            ),
            started_at=now,
            completed_at=now,
        )
        db.add(extraction)
        db.flush()
        for name, value in values.items():
            state = states.get(
                name,
                (
                    ExtractionFieldValueState.PRESENT
                    if value is not None
                    else ExtractionFieldValueState.NOT_OBSERVED
                ),
            )
            db.add(
                ExtractionField(
                    organization_id=seeded_tenant.organization_one_id,
                    extraction_id=extraction.id,
                    field_name=name,
                    value_state=state,
                    raw_value_json=None,
                    normalized_value_json=(
                        value if state == ExtractionFieldValueState.PRESENT else None
                    ),
                    confidence=None,
                )
            )
        return PromotionSeed(
            invoice_id=invoice.id,
            version_id=version.id,
            extraction_id=extraction.id,
            document_id=document.id,
            vendor_id=vendor.id,
        )


def _grant(grant_permissions, seeded_tenant, *permissions: P) -> None:
    grant_permissions(
        seeded_tenant.user_one_id,
        seeded_tenant.organization_one_id,
        *permissions,
    )


def _url(seeded_tenant, seed: PromotionSeed) -> str:
    return (
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{seed.invoice_id}/extractions/{seed.extraction_id}/promote"
    )


def _headers(seeded_tenant, etag: str = '"1"') -> dict[str, str]:
    return {**seeded_tenant.headers_for_one(), "If-Match": etag}


def _promote(api_context, seeded_tenant, seed: PromotionSeed, **kwargs):
    return api_context.client.post(
        _url(seeded_tenant, seed),
        headers=kwargs.pop("headers", _headers(seeded_tenant)),
        json=kwargs.pop("json", {"reason": "  Accepted after human review  "}),
        **kwargs,
    )


def test_promotion_appends_complete_version_copies_lines_and_records_provenance(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_promotion(api_context, seeded_tenant)
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)

    response = _promote(api_context, seeded_tenant, seed)

    assert response.status_code == 200, response.json()
    assert response.headers["etag"] == '"2"'
    assert response.json()["invoice_number"] == "PROMOTED-002"
    assert response.json()["vendor_id"] == str(seed.vendor_id)
    assert response.json()["current_version_number"] == 2
    assert response.json()["row_version"] == 2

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
        original, promoted = versions
        assert original.id == seed.version_id
        assert original.origin == "DIRECT_ENTRY"
        assert original.source_extraction_id is None
        assert promoted.origin == "PROMOTION"
        assert promoted.supersedes_version_id == original.id
        assert promoted.source_extraction_id == seed.extraction_id
        assert promoted.version_number == 2
        assert promoted.vendor_id == original.vendor_id == seed.vendor_id
        assert promoted.invoice_number == "PROMOTED-002"
        assert promoted.invoice_date == date(2026, 3, 4)
        assert promoted.currency == "USD"
        assert promoted.subtotal == Decimal("200.00")
        assert promoted.tax == Decimal("36.00")
        assert promoted.total == Decimal("236.00")
        assert promoted.source_recorded_at is None
        assert promoted.created_by_actor_type == "HUMAN"
        assert promoted.created_by_user_id == seeded_tenant.user_one_id
        assert promoted.reason == "Accepted after human review"
        assert invoice.current_version_id == promoted.id
        assert invoice.row_version == 2
        assert invoice.status == InvoiceStatus.NEEDS_REVIEW

        # The compatibility columns remain deliberately stale.
        assert invoice.invoice_number == "LEGACY-001"
        assert invoice.invoice_date == date(2026, 1, 1)
        assert invoice.currency == "INR"
        assert invoice.subtotal == Decimal("100.00")
        assert invoice.tax == Decimal("18.00")
        assert invoice.total == Decimal("118.00")

        source_lines = list(
            db.scalars(
                select(InvoiceLineVersion).where(
                    InvoiceLineVersion.invoice_version_id == original.id
                )
            )
        )
        promoted_lines = list(
            db.scalars(
                select(InvoiceLineVersion).where(
                    InvoiceLineVersion.invoice_version_id == promoted.id
                )
            )
        )
        assert len(source_lines) == len(promoted_lines) == 1
        assert promoted_lines[0].id != source_lines[0].id
        for name in (
            "line_position", "description", "item_reference", "hsn_sac",
            "quantity", "unit", "unit_price", "discount_amount",
            "taxable_amount", "tax_amount", "line_total",
        ):
            assert getattr(promoted_lines[0], name) == getattr(source_lines[0], name)

        event = db.scalar(
            select(AuditEvent).where(
                AuditEvent.event_type == "invoice.extraction_candidate_promoted"
            )
        )
        assert event is not None
        assert event.actor_user_id == seeded_tenant.user_one_id
        assert event.event_metadata["source_extraction_id"] == str(seed.extraction_id)
        assert event.event_metadata["source_document_id"] == str(seed.document_id)
        assert event.event_metadata["previous_version_id"] == str(original.id)
        assert event.event_metadata["new_version_id"] == str(promoted.id)
        assert event.event_metadata["changed_fields"] == [
            "currency", "invoice_date", "invoice_number", "subtotal", "tax", "total"
        ]
        assert event.event_metadata["authorization"] == {
            "decision": "ALLOWED",
            "required_permissions": [
                P.DOCUMENT_READ.value,
                P.INVOICE_CORRECT.value,
            ],
        }

    history = api_context.client.get(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{seed.invoice_id}/extractions/{seed.extraction_id}",
        headers=seeded_tenant.headers_for_one(),
    )
    assert history.status_code == 200
    assert history.json()["promoted_invoice_version_id"] == str(promoted.id)


def test_not_observed_subtotal_and_tax_promote_as_null_with_zero_lines(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_promotion(
        api_context,
        seeded_tenant,
        fields=_candidate_values(subtotal=None, tax=None, total="236.00"),
        with_line=False,
    )
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    response = _promote(api_context, seeded_tenant, seed)
    assert response.status_code == 200
    assert response.json()["subtotal"] is None
    assert response.json()["tax"] is None
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, seed.invoice_id)
        promoted = db.get(InvoiceVersion, invoice.current_version_id)
        assert promoted.subtotal is None and promoted.tax is None
        assert db.scalar(
            select(func.count()).select_from(InvoiceLineVersion).where(
                InvoiceLineVersion.invoice_version_id == promoted.id
            )
        ) == 0


@pytest.mark.parametrize(
    ("field_name", "state"),
    [
        ("invoice_number", ExtractionFieldValueState.NOT_OBSERVED),
        ("invoice_date", ExtractionFieldValueState.NOT_OBSERVED),
        ("currency", ExtractionFieldValueState.NOT_OBSERVED),
        ("total", ExtractionFieldValueState.NOT_OBSERVED),
        ("vendor_name", ExtractionFieldValueState.NOT_OBSERVED),
        ("subtotal", ExtractionFieldValueState.LEGACY_UNKNOWN),
        ("tax", ExtractionFieldValueState.LEGACY_UNKNOWN),
    ],
)
def test_unpromotable_field_states_leave_authority_unchanged(
    api_context, seeded_tenant, grant_permissions, field_name, state,
):
    values = _candidate_values()
    values[field_name] = None
    seed = _seed_promotion(
        api_context,
        seeded_tenant,
        fields=values,
        field_states={field_name: state},
    )
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    response = _promote(api_context, seeded_tenant, seed)
    assert response.status_code == 409
    _assert_unchanged(api_context, seed)


@pytest.mark.parametrize("amount", ["1.001", "10000000000000000.00"])
def test_unrepresentable_numeric_never_rounds_or_overflows(
    api_context, seeded_tenant, grant_permissions, amount,
):
    seed = _seed_promotion(
        api_context,
        seeded_tenant,
        fields=_candidate_values(subtotal=None, tax=None, total=amount),
    )
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    response = _promote(api_context, seeded_tenant, seed)
    assert response.status_code == 409
    _assert_unchanged(api_context, seed)


def test_noop_and_repromotion_are_conflicts_without_extra_history(
    api_context, seeded_tenant, grant_permissions,
):
    noop = _seed_promotion(
        api_context,
        seeded_tenant,
        fields=_candidate_values(
            invoice_number="AUTH-001",
            invoice_date="2026-01-02",
            currency="INR",
            subtotal="100.00",
            tax="18.00",
            total="118.00",
        ),
    )
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    assert _promote(api_context, seeded_tenant, noop).status_code == 409
    _assert_unchanged(api_context, noop)

    seed = _seed_promotion(api_context, seeded_tenant, with_line=False)
    assert _promote(api_context, seeded_tenant, seed).status_code == 200
    stale_retry = _promote(api_context, seeded_tenant, seed)
    refreshed_retry = _promote(
        api_context,
        seeded_tenant,
        seed,
        headers=_headers(seeded_tenant, '"2"'),
    )
    assert stale_retry.status_code == 412
    assert refreshed_retry.status_code == 409
    with api_context.session_factory() as db:
        assert db.scalar(
            select(func.count()).select_from(InvoiceVersion).where(
                InvoiceVersion.invoice_id == seed.invoice_id
            )
        ) == 2


@pytest.mark.parametrize(
    ("if_match", "expected_status"),
    [
        (None, 428),
        ('W/"1"', 400),
        ("*", 400),
        ("1", 400),
        ('"1", "2"', 400),
        ('"0"', 400),
    ],
)
def test_promotion_uses_strict_if_match_contract(
    api_context, seeded_tenant, grant_permissions, if_match, expected_status,
):
    seed = _seed_promotion(api_context, seeded_tenant, with_line=False)
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    headers = seeded_tenant.headers_for_one()
    if if_match is not None:
        headers = {**headers, "If-Match": if_match}
    response = _promote(api_context, seeded_tenant, seed, headers=headers)
    assert response.status_code == expected_status
    _assert_unchanged(api_context, seed)


@pytest.mark.parametrize(
    ("status_value", "expected"),
    [
        (InvoiceStatus.PROCESSING, 200),
        (InvoiceStatus.NEEDS_REVIEW, 200),
        (InvoiceStatus.VALIDATION_REQUIRED, 200),
        (InvoiceStatus.VALIDATED, 200),
        (InvoiceStatus.RECEIVED, 409),
        (InvoiceStatus.EXCEPTION, 409),
        (InvoiceStatus.READY_FOR_APPROVAL, 409),
        (InvoiceStatus.APPROVED, 409),
        (InvoiceStatus.COMPLETED, 409),
    ],
)
def test_promotion_workflow_eligibility_is_exact(
    api_context, seeded_tenant, grant_permissions, status_value, expected,
):
    seed = _seed_promotion(
        api_context, seeded_tenant, status=status_value, with_line=False
    )
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    response = _promote(api_context, seeded_tenant, seed)
    assert response.status_code == expected
    if expected == 409:
        _assert_unchanged(api_context, seed)


@pytest.mark.parametrize(
    ("origin", "status_value", "integrity"),
    [
        (
            ExtractionRecordOrigin.LEGACY_MIGRATED,
            ExtractionStatus.COMPLETED,
            ExtractionInputIntegrityStatus.LEGACY_UNKNOWN,
        ),
        (
            ExtractionRecordOrigin.LIVE_EXTRACTION,
            ExtractionStatus.FAILED,
            ExtractionInputIntegrityStatus.FAILED,
        ),
    ],
)
def test_ineligible_attempt_never_changes_authority(
    api_context, seeded_tenant, grant_permissions, origin, status_value, integrity,
):
    seed = _seed_promotion(
        api_context,
        seeded_tenant,
        record_origin=origin,
        extraction_status=status_value,
        integrity=integrity,
        with_line=False,
    )
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    response = _promote(api_context, seeded_tenant, seed)
    assert response.status_code == 409
    _assert_unchanged(api_context, seed)


def test_missing_authority_or_source_is_explicit_and_never_mutates(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_promotion(api_context, seeded_tenant, with_line=False)
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    with api_context.session_factory.begin() as db:
        db.get(Invoice, seed.invoice_id).current_version_id = None
    missing_authority = _promote(api_context, seeded_tenant, seed)
    assert missing_authority.status_code == 409
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, seed.invoice_id)
        assert invoice.current_version_id is None
        assert invoice.row_version == 1
        assert db.scalar(select(func.count()).select_from(InvoiceVersion)) == 1

    with api_context.session_factory.begin() as db:
        db.get(Invoice, seed.invoice_id).current_version_id = seed.version_id
    missing_source = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_one_id}"
        f"/invoices/{seed.invoice_id}/extractions/{uuid4()}/promote",
        headers=_headers(seeded_tenant),
        json={"reason": "Missing source must not change authority"},
    )
    assert missing_source.status_code == 404
    _assert_unchanged(api_context, seed)


def test_deterministically_invalid_candidate_is_not_accounting_truth(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_promotion(
        api_context,
        seeded_tenant,
        fields=_candidate_values(subtotal="100.00", tax="18.00", total="999.00"),
        with_line=False,
    )
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    response = _promote(api_context, seeded_tenant, seed)
    assert response.status_code == 409
    _assert_unchanged(api_context, seed)


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_promotion_requires_normalized_nonblank_reason(
    api_context, seeded_tenant, grant_permissions, reason,
):
    seed = _seed_promotion(api_context, seeded_tenant, with_line=False)
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    body = {} if reason is None else {"reason": reason}
    response = _promote(api_context, seeded_tenant, seed, json=body)
    assert response.status_code == 422
    _assert_unchanged(api_context, seed)


def test_promotion_requires_both_permissions(api_context, seeded_tenant, grant_permissions):
    seed = _seed_promotion(api_context, seeded_tenant, with_line=False)
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT)
    response = _promote(api_context, seeded_tenant, seed)
    assert response.status_code == 403
    _assert_unchanged(api_context, seed)


def test_wrong_tenant_receives_safe_not_found_without_authority_change(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_promotion(api_context, seeded_tenant, with_line=False)
    grant_permissions(
        seeded_tenant.user_two_id,
        seeded_tenant.organization_two_id,
        P.INVOICE_CORRECT,
        P.DOCUMENT_READ,
    )
    response = api_context.client.post(
        f"/api/v1/organizations/{seeded_tenant.organization_two_id}"
        f"/invoices/{seed.invoice_id}/extractions/{seed.extraction_id}/promote",
        headers={**seeded_tenant.headers_for_two(), "If-Match": '"1"'},
        json={"reason": "Must remain tenant isolated"},
    )
    assert response.status_code == 404
    _assert_unchanged(api_context, seed)


def test_nonnull_legal_entity_requires_scope_but_null_remains_organization_level(
    api_context, seeded_tenant, grant_permissions,
):
    with api_context.session_factory.begin() as db:
        entity = LegalEntity(
            organization_id=seeded_tenant.organization_one_id,
            name="Promotion entity",
            status=LegalEntityStatus.ACTIVE,
        )
        db.add(entity)
        db.flush()
        entity_id = entity.id
    scoped = _seed_promotion(
        api_context,
        seeded_tenant,
        legal_entity_id=entity_id,
        with_line=False,
    )
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    denied = _promote(api_context, seeded_tenant, scoped)
    assert denied.status_code == 403
    _assert_unchanged(api_context, scoped)
    with api_context.session_factory() as db:
        denial = db.scalar(
            select(AuditEvent)
            .where(AuditEvent.event_type == "authorization.material_denied")
            .order_by(AuditEvent.occurred_at.desc())
        )
        assert denial.event_metadata["action"] == "invoice.promote_candidate"
        assert denial.event_metadata["authorization"]["required_permissions"] == [
            P.DOCUMENT_READ.value,
            P.INVOICE_CORRECT.value,
        ]

    with api_context.session_factory.begin() as db:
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
                legal_entity_id=entity_id,
            )
        )
    assert _promote(api_context, seeded_tenant, scoped).status_code == 200

    transitional = _seed_promotion(api_context, seeded_tenant, with_line=False)
    assert _promote(api_context, seeded_tenant, transitional).status_code == 200
    with api_context.session_factory() as db:
        assert db.get(Invoice, transitional.invoice_id).legal_entity_id is None


def test_legal_scope_denial_precedes_authority_and_concurrency_disclosure(
    api_context, seeded_tenant, grant_permissions,
):
    with api_context.session_factory.begin() as db:
        entity = LegalEntity(
            organization_id=seeded_tenant.organization_one_id,
            name="No-leak promotion entity",
            status=LegalEntityStatus.ACTIVE,
        )
        db.add(entity)
        db.flush()
        entity_id = entity.id
    seed = _seed_promotion(
        api_context,
        seeded_tenant,
        legal_entity_id=entity_id,
        with_line=False,
    )
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    with api_context.session_factory.begin() as db:
        db.get(Invoice, seed.invoice_id).current_version_id = None
    response = _promote(
        api_context,
        seeded_tenant,
        seed,
        headers=_headers(seeded_tenant, '"999"'),
    )
    assert response.status_code == 403


def test_audit_failure_rolls_back_version_lines_pointer_and_row_version(
    api_context, seeded_tenant, grant_permissions, monkeypatch,
):
    seed = _seed_promotion(api_context, seeded_tenant)
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    original = invoice_service.record_audit_event

    def fail_promotion(*args, **kwargs):
        if kwargs.get("event_type") == "invoice.extraction_candidate_promoted":
            raise RuntimeError("promotion audit unavailable")
        return original(*args, **kwargs)

    monkeypatch.setattr(invoice_service, "record_audit_event", fail_promotion)
    with pytest.raises(RuntimeError, match="promotion audit unavailable"):
        _promote(api_context, seeded_tenant, seed)
    _assert_unchanged(api_context, seed)


def test_database_rejects_reused_promotion_provenance(
    api_context, seeded_tenant, grant_permissions,
):
    seed = _seed_promotion(api_context, seeded_tenant, with_line=False)
    _grant(grant_permissions, seeded_tenant, P.INVOICE_CORRECT, P.DOCUMENT_READ)
    assert _promote(api_context, seeded_tenant, seed).status_code == 200
    with api_context.session_factory() as db:
        invoice = db.get(Invoice, seed.invoice_id)
        current = db.get(InvoiceVersion, invoice.current_version_id)
        db.add(
            InvoiceVersion(
                organization_id=seeded_tenant.organization_one_id,
                invoice_id=seed.invoice_id,
                version_number=3,
                supersedes_version_id=current.id,
                origin="PROMOTION",
                vendor_id=seed.vendor_id,
                invoice_number="IMPOSSIBLE-REUSE",
                invoice_date=date(2026, 3, 4),
                currency="USD",
                subtotal=Decimal("200.00"),
                tax=Decimal("36.00"),
                total=Decimal("236.00"),
                source_recorded_at=None,
                source_extraction_id=seed.extraction_id,
                created_by_actor_type="HUMAN",
                created_by_user_id=seeded_tenant.user_one_id,
                reason="Must not reuse provenance",
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


def test_database_rejects_cross_invoice_or_nonpromotion_source_provenance(
    api_context, seeded_tenant,
):
    source = _seed_promotion(api_context, seeded_tenant, with_line=False)
    target = _seed_promotion(api_context, seeded_tenant, with_line=False)
    with api_context.session_factory() as db:
        db.add(
            InvoiceVersion(
                organization_id=seeded_tenant.organization_one_id,
                invoice_id=target.invoice_id,
                version_number=2,
                supersedes_version_id=target.version_id,
                origin="PROMOTION",
                vendor_id=target.vendor_id,
                invoice_number="CROSS-INVOICE",
                invoice_date=date(2026, 3, 4),
                currency="USD",
                subtotal=Decimal("200.00"),
                tax=Decimal("36.00"),
                total=Decimal("236.00"),
                source_recorded_at=None,
                source_extraction_id=source.extraction_id,
                created_by_actor_type="HUMAN",
                created_by_user_id=seeded_tenant.user_one_id,
                reason="Must not cross invoice boundaries",
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()

    unpromoted = _seed_promotion(api_context, seeded_tenant, with_line=False)
    with api_context.session_factory() as db:
        db.add(
            InvoiceVersion(
                organization_id=seeded_tenant.organization_one_id,
                invoice_id=unpromoted.invoice_id,
                version_number=2,
                supersedes_version_id=unpromoted.version_id,
                origin="HUMAN_CORRECTION",
                vendor_id=unpromoted.vendor_id,
                invoice_number="FALSE-PROVENANCE",
                invoice_date=date(2026, 3, 4),
                currency="USD",
                subtotal=Decimal("200.00"),
                tax=Decimal("36.00"),
                total=Decimal("236.00"),
                source_recorded_at=None,
                source_extraction_id=unpromoted.extraction_id,
                created_by_actor_type="HUMAN",
                created_by_user_id=seeded_tenant.user_one_id,
                reason="Must not attach extraction to a correction",
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


def _assert_unchanged(api_context, seed: PromotionSeed) -> None:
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
            select(func.count()).select_from(AuditEvent).where(
                AuditEvent.event_type == "invoice.extraction_candidate_promoted",
                AuditEvent.entity_id == seed.invoice_id,
            )
        ) == 0
