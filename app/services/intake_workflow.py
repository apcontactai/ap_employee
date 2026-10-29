"""Bounded human operations projection over accepted M4 records; no writes."""
from uuid import UUID

from sqlalchemy import select

from app.db.session import establish_validated_tenant_context
from app.domain.document_review import DocumentReview, DocumentReviewRevision
from app.domain.document_understanding import DocumentUnderstandingRequest, DocumentUnderstandingState, DocumentUnderstandingAttempt
from app.domain.intake import IntakeAttachment, IntakeSubmission
from app.domain.models import BackgroundJob, DocumentLink
from app.domain.permissions import PermissionCode as P
from app.services.authorization import AuthorizationDeniedError, require_legal_entity_scope, require_permissions
from app.services.document_retrieval import DocumentNotReleasedError, released_document_query
from app.services.document_review import read_review
from app.services.errors import ResourceNotFoundError
from app.services.intake import intake_status
from app.services.invoice import authorize_invoice_evidence_access


def _access(db, tenant):
    # This projection includes human review state, so uses the accepted queue's
    # permission pair. Upload-only users retain the existing upload/receipt API.
    require_permissions(db, tenant, [P.DOCUMENT_READ, P.INVOICE_REVIEW])
    establish_validated_tenant_context(db, tenant.organization_id)


def _scope(db, tenant, document_id):
    links = db.scalars(select(DocumentLink.invoice_id).where(
        DocumentLink.organization_id == tenant.organization_id,
        DocumentLink.document_id == document_id).limit(101)).all()
    if len(links) > 100:
        raise ResourceNotFoundError("Intake workflow unavailable.")
    for invoice_id in links:
        authorize_invoice_evidence_access(db, organization_id=tenant.organization_id,
            actor_user_id=tenant.user_id, invoice_id=invoice_id)
    revision = db.scalar(select(DocumentReviewRevision).join(DocumentReview,
        (DocumentReview.current_revision_id == DocumentReviewRevision.id) &
        (DocumentReview.organization_id == DocumentReviewRevision.organization_id)).where(
            DocumentReview.organization_id == tenant.organization_id,
            DocumentReview.document_id == document_id))
    # An unpromoted review can already select an entity/target. Neither its
    # existence nor filenames should leak through a lower-trust receipt list.
    if revision:
        if revision.snapshot.get("legal_entity_id"):
            require_legal_entity_scope(db, tenant, UUID(revision.snapshot["legal_entity_id"]))
        if revision.snapshot.get("target_invoice_id"):
            authorize_invoice_evidence_access(db, organization_id=tenant.organization_id,
                actor_user_id=tenant.user_id, invoice_id=UUID(revision.snapshot["target_invoice_id"]))


def _understanding(db, tenant, document_id):
    request = db.scalar(select(DocumentUnderstandingRequest).where(
        DocumentUnderstandingRequest.organization_id == tenant.organization_id,
        DocumentUnderstandingRequest.document_id == document_id,
        DocumentUnderstandingRequest.pipeline_version == 1))
    if request is None:
        return None
    job = db.scalar(select(BackgroundJob).where(BackgroundJob.id == request.job_id,
        BackgroundJob.organization_id == tenant.organization_id))
    state = db.scalar(select(DocumentUnderstandingState).where(
        DocumentUnderstandingState.organization_id == tenant.organization_id,
        DocumentUnderstandingState.document_id == document_id))
    attempt = db.scalar(select(DocumentUnderstandingAttempt).where(
        DocumentUnderstandingAttempt.run_id == state.attempt_run_id,
        DocumentUnderstandingAttempt.organization_id == tenant.organization_id)) if state else None
    return dict(job_status=job.status.value, attempt_count=job.attempt_count,
        next_attempt_at=job.run_after.isoformat() if job.status.value in {"PENDING", "RETRY"} else None,
        outcome=attempt.outcome if attempt else None, problem=attempt.code if attempt else None,
        classification=attempt.classification if attempt else None)


def _receipt(db, tenant, submission):
    attachments = db.scalars(select(IntakeAttachment).where(
        IntakeAttachment.submission_id == submission.id,
        IntakeAttachment.organization_id == tenant.organization_id).order_by(IntakeAttachment.ordinal).limit(11)).all()
    if len(attachments) > 10:
        raise ResourceNotFoundError("Intake workflow unavailable.")
    for attachment in attachments:
        if attachment.document_id:
            _scope(db, tenant, attachment.document_id)
    result = intake_status(db, tenant=tenant, submission_id=submission.id)
    result["created_at"] = submission.created_at.isoformat()
    result["attention_required"] = False
    for attachment in result["attachments"]:
        document_id = UUID(attachment["document_id"]) if attachment["document_id"] else None
        released = bool(document_id and db.scalar(released_document_query(document_id, tenant.organization_id)))
        attachment.update(released=released, understanding=None, review=None)
        attention = bool(attachment["failure_code"] or attachment["security_status"] in {
            "REJECTED", "REVIEW_REQUIRED", "SECURITY_ERROR"} or attachment.get("scan_job_status") == "DEAD_LETTER")
        if released:
            understanding = _understanding(db, tenant, document_id)
            attachment["understanding"] = understanding
            if understanding:
                attention |= understanding["job_status"] == "DEAD_LETTER"
                if understanding["outcome"] in {"CANDIDATES", "NEEDS_REVIEW", "UNREADABLE"}:
                    try:
                        review = read_review(db, tenant=tenant, document_id=document_id)
                        promotion = review.get("promotion")
                        attachment["review"] = dict(state=review["state"],
                            invoice_id=review.get("invoice_id"), promotion={name: promotion[name]
                                for name in ("invoice_id", "invoice_version_id")} if promotion else None)
                        attention |= review["state"] not in {"PROMOTED", "REVIEWED_NON_INVOICE"}
                    except DocumentNotReleasedError:
                        # A concurrent release change never grants a review link.
                        attachment["released"] = False
                        attachment["understanding"] = None
        attachment["attention_required"] = attention
        result["attention_required"] |= attention
    return result


def read_workflow(db, *, tenant, submission_id):
    _access(db, tenant)
    submission = db.scalar(select(IntakeSubmission).where(IntakeSubmission.id == submission_id,
        IntakeSubmission.organization_id == tenant.organization_id))
    if submission is None:
        raise ResourceNotFoundError("Intake workflow unavailable.")
    return _receipt(db, tenant, submission)


def list_workflow(db, *, tenant, limit=20, offset=0, attention_only=False):
    _access(db, tenant)
    # Scan at most 100 receipts per request. The cursor counts examined rows,
    # including inaccessible and filtered receipts, so sparse pages can advance.
    candidates = db.scalars(select(IntakeSubmission).where(
        IntakeSubmission.organization_id == tenant.organization_id).order_by(
            IntakeSubmission.created_at.desc(), IntakeSubmission.id.desc()).offset(offset).limit(101)).all()
    items, scanned = [], 0
    for submission in candidates[:100]:
        scanned += 1
        try:
            item = _receipt(db, tenant, submission)
        except (AuthorizationDeniedError, ResourceNotFoundError):
            continue
        if not attention_only or item["attention_required"]:
            items.append(item)
        if len(items) == limit:
            break
    return dict(items=items, next_offset=offset + scanned if scanned < len(candidates) else None)
