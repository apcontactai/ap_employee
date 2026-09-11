from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.ai.dependencies import get_extraction_service
from app.ai.extraction import InvoiceExtractionService
from app.api.deps import TenantContext, get_tenant_context
from app.db.session import get_db
from app.schemas.invoice import (
    InvoiceCreate,
    InvoiceDocumentRead,
    InvoiceExtractionRead,
    InvoiceRead,
    WorkflowExceptionRequest,
    InvoiceValidationRead,
)
from app.services.errors import InvalidInvoiceStatusTransition, ResourceNotFoundError
from app.services.extraction import extract_invoice_document
from app.services.workflow import InvoiceWorkflowService
from app.services.invoice import (
    attach_document,
    create_invoice,
    get_invoice,
    get_invoice_document,
    list_invoices,
    validate_and_persist_invoice,
)
from app.storage.dependencies import get_document_storage
from app.storage.local import DocumentTooLargeError, LocalFilesystemDocumentStorage

router = APIRouter(prefix="/organizations/{organization_id}/invoices", tags=["invoices"])


@router.post("", response_model=InvoiceRead, status_code=status.HTTP_201_CREATED)
def create_invoice_endpoint(
    organization_id: UUID,
    payload: InvoiceCreate,
    tenant: Annotated[TenantContext, Depends(get_tenant_context)],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        return create_invoice(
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
    except ResourceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error


@router.get("", response_model=list[InvoiceRead])
def list_invoices_endpoint(
    organization_id: UUID,
    _: Annotated[TenantContext, Depends(get_tenant_context)],
    db: Session = Depends(get_db),
    limit: int = Query(default=100, ge=1, le=100),
) -> list[InvoiceRead]:
    return list_invoices(db, organization_id=organization_id, limit=limit)


@router.post(
    "/{invoice_id}/documents",
    response_model=InvoiceDocumentRead,
    status_code=status.HTTP_201_CREATED,
)
def attach_document_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
    storage: LocalFilesystemDocumentStorage = Depends(get_document_storage),
) -> InvoiceDocumentRead:
    try:
        return attach_document(
            db,
            storage=storage,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
            original_filename=file.filename or "document",
            content_type=file.content_type,
            source=file.file,
        )
    except ResourceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except DocumentTooLargeError as error:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(error),
        ) from error
    finally:
        file.file.close()


@router.get("/{invoice_id}/documents/{document_id}", response_model=InvoiceDocumentRead)
def get_invoice_document_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    document_id: UUID,
    _: Annotated[TenantContext, Depends(get_tenant_context)],
    db: Session = Depends(get_db),
) -> InvoiceDocumentRead:
    try:
        return get_invoice_document(
            db,
            organization_id=organization_id,
            invoice_id=invoice_id,
            document_id=document_id,
        )
    except ResourceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error


@router.post(
    "/{invoice_id}/documents/{document_id}/extract",
    response_model=InvoiceExtractionRead,
)
async def extract_invoice_document_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    document_id: UUID,
    tenant: Annotated[TenantContext, Depends(get_tenant_context)],
    extraction_service: Annotated[
        InvoiceExtractionService,
        Depends(get_extraction_service),
    ],
    db: Session = Depends(get_db),
    storage: LocalFilesystemDocumentStorage = Depends(get_document_storage),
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


@router.post("/{invoice_id}/validate", response_model=InvoiceValidationRead)
def validate_invoice_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(get_tenant_context)],
    db: Session = Depends(get_db),
) -> InvoiceValidationRead:
    try:
        validation, _ = validate_and_persist_invoice(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            invoice_id=invoice_id,
        )
        return InvoiceValidationRead.model_validate(validation)
    except ResourceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.post("/{invoice_id}/workflow/process", response_model=InvoiceRead)
def process_invoice_workflow_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(get_tenant_context)],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        return InvoiceWorkflowService(db).process(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=tenant.user_id,
        )
    except ResourceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.post("/{invoice_id}/workflow/ready-for-approval", response_model=InvoiceRead)
def ready_for_approval_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(get_tenant_context)],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        return InvoiceWorkflowService(db).mark_ready_for_approval(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=tenant.user_id,
        )
    except ResourceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.post("/{invoice_id}/workflow/approve", response_model=InvoiceRead)
def approve_invoice_workflow_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(get_tenant_context)],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        return InvoiceWorkflowService(db).approve(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=tenant.user_id,
        )
    except ResourceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.post("/{invoice_id}/workflow/complete", response_model=InvoiceRead)
def complete_invoice_workflow_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(get_tenant_context)],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        return InvoiceWorkflowService(db).complete(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=tenant.user_id,
        )
    except ResourceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.post("/{invoice_id}/workflow/exception", response_model=InvoiceRead)
def exception_invoice_workflow_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    payload: WorkflowExceptionRequest,
    tenant: Annotated[TenantContext, Depends(get_tenant_context)],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        return InvoiceWorkflowService(db).exception(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=tenant.user_id,
            reason=payload.reason.strip(),
        )
    except ResourceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.post("/{invoice_id}/workflow/restart", response_model=InvoiceRead)
def restart_invoice_workflow_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    tenant: Annotated[TenantContext, Depends(get_tenant_context)],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        return InvoiceWorkflowService(db).restart(
            organization_id=organization_id,
            invoice_id=invoice_id,
            actor_user_id=tenant.user_id,
        )
    except ResourceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except InvalidInvoiceStatusTransition as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.get("/{invoice_id}", response_model=InvoiceRead)
def get_invoice_endpoint(
    organization_id: UUID,
    invoice_id: UUID,
    _: Annotated[TenantContext, Depends(get_tenant_context)],
    db: Session = Depends(get_db),
) -> InvoiceRead:
    try:
        return get_invoice(db, organization_id=organization_id, invoice_id=invoice_id)
    except ResourceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error