import re
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.ai.dependencies import get_extraction_service
from app.ai.extraction import InvoiceExtractionService
from app.api.deps import (
    TenantContext,
    raise_material_authorization_denial,
    require_material_permissions,
    require_permissions,
)
from app.domain.permissions import PermissionCode as P
from app.db.session import get_audit_db, get_db
from app.schemas.invoice import (
    InvoiceCandidatePromotionRequest,
    InvoiceCreate,
    InvoiceDocumentRead,
    InvoiceExtractionRead,
    InvoiceRead,
    InvoiceReconciliationRead,
    InvoiceReviewUpdate,
    InvoiceValidationRead,
    WorkflowExceptionRequest,
)
from app.services.errors import (
    AuthoritativeInvoiceStateError,
    CandidatePromotionError,
    InvalidInvoiceStatusTransition,
    NoCandidatePromotionChangesError,
    NoInvoiceCorrectionChangesError,
    ResourceNotFoundError,
    StaleInvoiceVersionError,
)
from app.services.authorization import AuthorizationDeniedError
from app.services.extraction import extract_invoice_document
from app.services.extraction_history import (
    get_extraction_attempt,
    get_latest_extraction_attempt,
    list_extraction_attempts,
    to_extraction_projection,
)
from app.services.invoice import (
    InvoiceReadProjection,
    attach_document,
    authorize_invoice_evidence_access,
    create_invoice,
    get_invoice_document,
    get_latest_invoice_document,
    get_invoice_read,
    list_invoices,
    promote_extraction_candidate,
    update_invoice_after_review,
    validate_and_persist_invoice,
)
from app.services.reconciliation import reconcile_invoice
from app.services.derived_result_freshness import (
    reconciliation_freshness,
    validation_authority_freshness,
    validation_freshness,
)
from app.services.derived_result_history import (
    current_vendor_name,
    list_reconciliations,
    list_validations,
    lock_invoice_for_freshness_read,
)
from app.services.workflow import InvoiceWorkflowService
from app.storage.dependencies import get_document_storage
from app.storage.local import (
    DocumentTooLargeError,
    LocalFilesystemDocumentStorage,
)


router = APIRouter(
    prefix="/organizations/{organization_id}/invoices",
    tags=["invoices"],
)


def _validation_read(validation, current_version_id: UUID | None) -> InvoiceValidationRead:
    return InvoiceValidationRead(
        id=validation.id,
        invoice_id=validation.invoice_id,
        source_invoice_version_id=validation.source_invoice_version_id,
        authority_freshness_state=validation_authority_freshness(
            validation, current_version_id
        ).value,
        freshness_state=validation_freshness(validation, current_version_id).value,
        passed_checks=validation.passed_checks,
        failed_checks=validation.failed_checks,
        warnings=validation.warnings,
        performed_at=validation.performed_at,
    )


def _reconciliation_read(
    reconciliation, current_version_id: UUID | None, vendor_name: str | None
) -> InvoiceReconciliationRead:
    return InvoiceReconciliationRead(
        id=reconciliation.id,
        organization_id=reconciliation.organization_id,
        invoice_id=reconciliation.invoice_id,
        extraction_id=reconciliation.extraction_id,
        source_invoice_version_id=reconciliation.source_invoice_version_id,
        overall_status=reconciliation.overall_status,
        results=reconciliation.results_json,
        performed_at=reconciliation.performed_at,
        freshness_state=reconciliation_freshness(
            reconciliation, current_version_id, vendor_name
        ).value,
    )


_STRONG_ROW_VERSION_ETAG = re.compile(r'^"([1-9][0-9]*)"$')


def _parse_required_if_match(values: list[str] | None) -> int:
    if not values:
        raise HTTPException(
            status_code=428,
            detail="A strong If-Match invoice row version is required.",
        )
    if len(values) != 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="If-Match must contain exactly one strong row-version tag.",
        )
    match = _STRONG_ROW_VERSION_ETAG.fullmatch(values[0].strip())
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="If-Match must contain exactly one strong row-version tag.",
        )
    return int(match.group(1))


def _set_invoice_etag(response: Response, row_version: int) -> None:
    response.headers["ETag"] = f'"{row_version}"'


def _get_invoice_read_or_conflict(
    db: Session,
    *,
    organization_id: UUID,
    invoice_id: UUID,
) -> InvoiceReadProjection:
    try:
        return get_invoice_read(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )
    except AuthoritativeInvoiceStateError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@router.post(
    "",
    response_model=InvoiceRead,
    status_code=status.HTTP_201_CREATED,
)
def create_invoice_endpoint(
    organization_id: UUID,
    payload: InvoiceCreate,
    response: Response,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_CREATE))],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        invoice = create_invoice(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            vendor_id=payload.vendor_id,
            invoice_number=payload.invoice_number,
            invoice_date=payload.invoice_date,
            currency=payload.currency,
            subtotal=payload.subtotal,
            tax=payload.tax,
            total=payload.total,
        )
        result = _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice.id,
        )
        _set_invoice_etag(response, result.row_version)
        return result
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error


@router.get(
    "",
    response_model=list[InvoiceRead],
)
def list_invoices_endpoint(
    organization_id: UUID,
    _: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_READ))],
    db: Session = Depends(get_db),
    limit: int = Query(
        default=100,
        ge=1,
        le=100,
    ),
) -> list[InvoiceRead]:
    try:
        return list_invoices(
            db,
            organization_id=organization_id,
            limit=limit,
        )
    except AuthoritativeInvoiceStateError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@router.post(
    "/{invoice_id}/documents",
    response_model=InvoiceDocumentRead,
    status_code=status.HTTP_201_CREATED,
    deprecated=True,
)
def attach_document_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(require_permissions(P.DOCUMENT_UPLOAD)),
    db: Session = Depends(get_db),
    storage: LocalFilesystemDocumentStorage = Depends(
        get_document_storage
    ),
) -> InvoiceDocumentRead:
    try:
        # New writes use document-first quarantined intake. Historical links,
        # reads and M2 evidence services remain available; do not attach an
        # unscanned M4 document to an executable invoice.
        authorize_invoice_evidence_access(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )
        raise HTTPException(410, "Use authenticated intake-submissions; new documents remain quarantined.")
    except AuthorizationDeniedError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation is not authorized.",
        ) from error
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except DocumentTooLargeError as error:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(error),
        ) from error
    finally:
        file.file.close()


@router.get(
    "/{invoice_id}/documents/{document_id}",
    response_model=InvoiceDocumentRead,
)
def get_invoice_document_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    document_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.DOCUMENT_READ))],
    db: Session = Depends(get_db),
) -> InvoiceDocumentRead:
    try:
        return get_invoice_document(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
            document_id=document_id,
        )
    except AuthorizationDeniedError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation is not authorized.",
        ) from error
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error


@router.post(
    "/{invoice_id}/documents/{document_id}/extract",
    response_model=InvoiceExtractionRead,
)
async def extract_invoice_document_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    document_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_PROCESS, P.DOCUMENT_READ))],
    extraction_service: Annotated[
        InvoiceExtractionService,
        Depends(get_extraction_service),
    ],
    db: Session = Depends(get_db),
    storage: LocalFilesystemDocumentStorage = Depends(
        get_document_storage
    ),
) -> InvoiceExtractionRead:
    try:
        return await extract_invoice_document(
            db,
            storage=storage,
            extraction_service=extraction_service,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
            document_id=document_id,
        )
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except AuthorizationDeniedError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation is not authorized.",
        ) from error


@router.get(
    "/{invoice_id}/extraction",
    response_model=InvoiceExtractionRead,
)
def get_latest_invoice_extraction_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.DOCUMENT_READ))],
    db: Session = Depends(get_db),
) -> InvoiceExtractionRead:
    try:
        authorize_invoice_evidence_access(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )

        extraction = get_latest_extraction_attempt(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

        if extraction is None:
            raise ResourceNotFoundError(
                "No extraction exists for this invoice."
            )

        return to_extraction_projection(extraction)

    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except AuthorizationDeniedError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation is not authorized.",
        ) from error


@router.get(
    "/{invoice_id}/extractions",
    response_model=list[InvoiceExtractionRead],
)
def list_invoice_extractions_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.DOCUMENT_READ))],
    db: Session = Depends(get_db),
    limit: int = Query(default=100, ge=1, le=100),
) -> list[InvoiceExtractionRead]:
    try:
        authorize_invoice_evidence_access(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )
        return [
            to_extraction_projection(attempt)
            for attempt in list_extraction_attempts(
                db,
                organization_id=organization_id,
                invoice_id=invoice_id,
                limit=limit,
            )
        ]
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except AuthorizationDeniedError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation is not authorized.",
        ) from error


@router.get(
    "/{invoice_id}/extractions/{extraction_id}",
    response_model=InvoiceExtractionRead,
)
def get_invoice_extraction_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    extraction_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.DOCUMENT_READ))],
    db: Session = Depends(get_db),
) -> InvoiceExtractionRead:
    try:
        authorize_invoice_evidence_access(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )
        return to_extraction_projection(
            get_extraction_attempt(
                db,
                organization_id=organization_id,
                invoice_id=invoice_id,
                extraction_id=extraction_id,
            )
        )
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except AuthorizationDeniedError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation is not authorized.",
        ) from error


@router.post(
    "/{invoice_id}/extractions/{extraction_id}/promote",
    response_model=InvoiceRead,
)
def promote_invoice_extraction_candidate_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    extraction_id: UUID,
    payload: InvoiceCandidatePromotionRequest,
    response: Response,
    tenant: Annotated[
        TenantContext,
        Depends(
            require_material_permissions(
                P.INVOICE_CORRECT,
                P.DOCUMENT_READ,
                action="invoice.promote_candidate",
                attempted_entity_type="invoice",
                attempted_entity_id_parameter="invoice_id",
            )
        ),
    ],
    if_match: Annotated[list[str] | None, Header(alias="If-Match")] = None,
    db: Session = Depends(get_db),
    audit_db: Session = Depends(get_audit_db),
) -> InvoiceRead:
    """Explicitly accept one immutable AI candidate as authoritative N+1."""

    expected_row_version = _parse_required_if_match(if_match)
    try:
        result = promote_extraction_candidate(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
            extraction_id=extraction_id,
            reason=payload.reason,
            expected_row_version=expected_row_version,
        )
        _set_invoice_etag(response, result.row_version)
        return result
    except AuthorizationDeniedError as error:
        raise_material_authorization_denial(
            request_db=db,
            audit_db=audit_db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            action="invoice.promote_candidate",
            permissions=(P.INVOICE_CORRECT, P.DOCUMENT_READ),
            reason=error.reason.value,
            attempted_entity_type="invoice",
            attempted_entity_id=invoice_id,
            existing_resource_verified=True,
        )
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except AuthoritativeInvoiceStateError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except (
        CandidatePromotionError,
        NoCandidatePromotionChangesError,
        InvalidInvoiceStatusTransition,
    ) as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except StaleInvoiceVersionError as error:
        raise HTTPException(
            status_code=status.HTTP_412_PRECONDITION_FAILED,
            detail=str(error),
        ) from error


@router.post(
    "/{invoice_id}/validate",
    response_model=InvoiceValidationRead,
)
def validate_invoice_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_PROCESS))],
    db: Session = Depends(get_db),
) -> InvoiceValidationRead:
    try:
        authorize_invoice_evidence_access(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )
        validation, _ = validate_and_persist_invoice(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )

        invoice = authorize_invoice_evidence_access(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )
        invoice = lock_invoice_for_freshness_read(db, invoice)
        return _validation_read(validation, invoice.current_version_id)

    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error

    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error

    except AuthoritativeInvoiceStateError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except AuthorizationDeniedError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation is not authorized.",
        ) from error


@router.get("/{invoice_id}/validations", response_model=list[InvoiceValidationRead])
def list_invoice_validations_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_PROCESS))],
    db: Session = Depends(get_db),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[InvoiceValidationRead]:
    try:
        invoice = authorize_invoice_evidence_access(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )
        invoice = lock_invoice_for_freshness_read(db, invoice)
        return [
            _validation_read(item, invoice.current_version_id)
            for item in list_validations(
                db, organization_id=organization_id, invoice_id=invoice_id,
                limit=limit, offset=offset,
            )
        ]
    except ResourceNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except AuthorizationDeniedError as error:
        db.rollback()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Operation is not authorized.") from error


@router.patch(
    "/{invoice_id}/review",
    response_model=InvoiceRead,
)
def update_invoice_after_review_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    payload: InvoiceReviewUpdate,
    response: Response,
    tenant: Annotated[
        TenantContext,
        Depends(
            require_material_permissions(
                P.INVOICE_CORRECT,
                action="invoice.correct",
                attempted_entity_type="invoice",
                attempted_entity_id_parameter="invoice_id",
            )
        ),
    ],
    if_match: Annotated[list[str] | None, Header(alias="If-Match")] = None,
    db: Session = Depends(get_db),
    audit_db: Session = Depends(get_audit_db),
) -> InvoiceRead:
    """
    Apply an explicit human correction to an invoice under review.

    This endpoint appends one complete authoritative invoice version.

    It does not:
    - copy values from AI extraction automatically;
    - approve the invoice;
    - complete the invoice;
    - perform payment;
    - perform accounting posting.
    """

    expected_row_version = _parse_required_if_match(if_match)

    try:
        result = update_invoice_after_review(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
            vendor_id=payload.vendor_id,
            invoice_number=payload.invoice_number,
            invoice_date=payload.invoice_date,
            currency=payload.currency,
            subtotal=payload.subtotal,
            tax=payload.tax,
            total=payload.total,
            reason=payload.reason,
            expected_row_version=expected_row_version,
        )
        _set_invoice_etag(response, result.row_version)
        return result

    except AuthorizationDeniedError as error:
        raise_material_authorization_denial(
            request_db=db,
            audit_db=audit_db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            action="invoice.correct",
            permissions=(P.INVOICE_CORRECT,),
            reason=error.reason.value,
            attempted_entity_type="invoice",
            attempted_entity_id=invoice_id,
            existing_resource_verified=True,
        )
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error

    except AuthoritativeInvoiceStateError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error

    except NoInvoiceCorrectionChangesError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error

    except StaleInvoiceVersionError as error:
        raise HTTPException(
            status_code=status.HTTP_412_PRECONDITION_FAILED,
            detail=str(error),
        ) from error

    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@router.post(
    "/{invoice_id}/reconciliation",
    response_model=InvoiceReconciliationRead,
)
def reconcile_invoice_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_REVIEW, P.DOCUMENT_READ))],
    extraction_id: UUID = Query(...),
    db: Session = Depends(get_db),
) -> InvoiceReconciliationRead:
    """
    Reconcile one invoice against one specific extraction.

    Reconciliation is observational only. It compares the stored
    invoice record with the selected extraction and persists the
    comparison without modifying either source.
    """

    try:
        authorize_invoice_evidence_access(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )
        reconciliation, _ = reconcile_invoice(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
            extraction_id=extraction_id,
        )

        db.commit()
        db.refresh(reconciliation)

        invoice = authorize_invoice_evidence_access(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )
        invoice = lock_invoice_for_freshness_read(db, invoice)
        return _reconciliation_read(
            reconciliation, invoice.current_version_id, current_vendor_name(db, invoice)
        )

    except ResourceNotFoundError as error:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error

    except ValueError as error:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error

    except AuthoritativeInvoiceStateError as error:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error

    except AuthorizationDeniedError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation is not authorized.",
        ) from error


@router.get("/{invoice_id}/reconciliations", response_model=list[InvoiceReconciliationRead])
def list_invoice_reconciliations_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_REVIEW, P.DOCUMENT_READ))],
    db: Session = Depends(get_db),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[InvoiceReconciliationRead]:
    try:
        invoice = authorize_invoice_evidence_access(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )
        invoice = lock_invoice_for_freshness_read(db, invoice)
        vendor_name = current_vendor_name(db, invoice)
        return [
            _reconciliation_read(item, invoice.current_version_id, vendor_name)
            for item in list_reconciliations(
                db, organization_id=organization_id, invoice_id=invoice_id,
                limit=limit, offset=offset,
            )
        ]
    except ResourceNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except AuthorizationDeniedError as error:
        db.rollback()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Operation is not authorized.") from error


@router.post(
    "/{invoice_id}/workflow/process",
    response_model=InvoiceRead,
)
async def process_invoice_workflow_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_PROCESS, P.DOCUMENT_READ))],
    extraction_service: Annotated[
        InvoiceExtractionService,
        Depends(get_extraction_service),
    ],
    db: Session = Depends(get_db),
    storage: LocalFilesystemDocumentStorage = Depends(
        get_document_storage
    ),
) -> InvoiceRead:
    """
    Start complete AP Employee invoice processing.

    The process endpoint intentionally coordinates the existing workflow
    and extraction services rather than duplicating their business logic.

    Flow:

        RECEIVED
            ↓
        PROCESSING
            ↓
        AI extraction
            ↓
        extraction validation
            ↓
        deterministic invoice validation
            ↓
        READY_FOR_APPROVAL / NEEDS_REVIEW

    If extraction itself fails, the extraction service records the failure
    and moves the invoice to EXCEPTION.

    AI output remains untrusted and does not directly approve, pay,
    create vendors, or perform accounting posting.
    """

    try:
        authorize_invoice_evidence_access(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )
        _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )
        document, _document_link = get_latest_invoice_document(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

        await extract_invoice_document(
            db,
            storage=storage,
            extraction_service=extraction_service,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
            document_id=document.id,
        )

        return _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error

    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error

    except AuthorizationDeniedError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation is not authorized.",
        ) from error


@router.post(
    "/{invoice_id}/workflow/ready-for-approval",
    response_model=InvoiceRead,
)
def ready_for_approval_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_REVIEW))],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        authorize_invoice_evidence_access(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )
        _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )
        InvoiceWorkflowService(db).mark_ready_for_approval(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=tenant.user_id,
        )
        return _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error

    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except AuthoritativeInvoiceStateError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except AuthorizationDeniedError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation is not authorized.",
        ) from error


@router.post(
    "/{invoice_id}/workflow/approve",
    response_model=InvoiceRead,
)
def approve_invoice_workflow_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[
        TenantContext,
        Depends(
            require_material_permissions(
                P.APPROVAL_DECIDE,
                action="invoice.approve",
                attempted_entity_type="invoice",
                attempted_entity_id_parameter="invoice_id",
            )
        ),
    ],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )
        InvoiceWorkflowService(db).approve(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=tenant.user_id,
        )
        return _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error

    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@router.post(
    "/{invoice_id}/workflow/complete",
    response_model=InvoiceRead,
)
def complete_invoice_workflow_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[
        TenantContext,
        Depends(
            require_material_permissions(
                P.INVOICE_COMPLETE,
                action="invoice.complete",
                attempted_entity_type="invoice",
                attempted_entity_id_parameter="invoice_id",
            )
        ),
    ],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )
        InvoiceWorkflowService(db).complete(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=tenant.user_id,
        )
        return _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error

    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@router.post(
    "/{invoice_id}/workflow/exception",
    response_model=InvoiceRead,
)
def exception_invoice_workflow_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    payload: WorkflowExceptionRequest,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_REVIEW))],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )
        InvoiceWorkflowService(db).exception(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=tenant.user_id,
            reason=payload.reason.strip(),
        )
        return _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error

    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@router.post(
    "/{invoice_id}/workflow/restart",
    response_model=InvoiceRead,
)
def restart_invoice_workflow_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_REVIEW))],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )
        InvoiceWorkflowService(db).restart(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=tenant.user_id,
        )
        return _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )

    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error

    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@router.get(
    "/{invoice_id}",
    response_model=InvoiceRead,
)
def get_invoice_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    response: Response,
    _: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_READ))],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        result = _get_invoice_read_or_conflict(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
        )
        _set_invoice_etag(response, result.row_version)
        return result

    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
