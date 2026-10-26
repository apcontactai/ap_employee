"""Synchronous human review. Each mutation owns exactly one business commit.

PostgreSQL independently guards references, completeness and promotion mapping.
No function here changes a machine attempt, field or evidence anchor.
"""
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
import json
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.audit.service import allowed_human_authorization_metadata, record_audit_event
from app.db.session import establish_validated_tenant_context
from app.domain.document_review import DocumentPromotion, DocumentReview, DocumentReviewRevision
from app.domain.document_understanding import DocumentUnderstandingAttempt, DocumentUnderstandingState
from app.domain.enums import InvoiceStatus
from app.domain.models import Document, DocumentLink, EvidenceAnchor, ExtractionField, Invoice, InvoiceLineVersion, InvoiceVersion, OrganizationMembership
from app.domain.permissions import PermissionCode as P
from app.domain.review_facts import HEADER_COLUMNS, LINE_COLUMNS, MONEY_FIELDS, SIX_DECIMAL_FIELDS
from app.schemas.document_review import InitializeReview, ReviewLine, ReviewSnapshot, ReviewedValue, fingerprint
from app.services.authorization import AuthorizationDeniedError, AuthorizationDenialReason, require_legal_entity_scope, require_permissions
from app.services.document_retrieval import _authorize
from app.services.document_understanding_read import read_understanding
from app.services.errors import ResourceNotFoundError
from app.services.invoice import authorize_invoice_evidence_access, lock_invoice_with_current_version


class ReviewError(ValueError):
    def __init__(self, code: str, status: int = 409):
        self.code, self.status = code, status
        super().__init__(code)


ELIGIBLE_STATUSES = {InvoiceStatus.NEEDS_REVIEW, InvoiceStatus.VALIDATION_REQUIRED, InvoiceStatus.VALIDATED}


class ReviewAuthorityDenied(AuthorizationDeniedError):
    def __init__(self, reason, action, permissions):
        super().__init__(reason)
        self.action, self.permissions = action, permissions


def _promotion_permission(db, tenant, *, creating):
    permissions = (P.DOCUMENT_READ, P.INVOICE_CORRECT, P.INVOICE_CREATE if creating else P.INVOICE_READ)
    try:
        require_permissions(db, tenant, permissions)
    except AuthorizationDeniedError as error:
        raise ReviewAuthorityDenied(error.reason, "document.promote_create" if creating else "document.promote_existing", permissions) from None


@contextmanager
def _command(db):
    try:
        yield
    except DBAPIError as error:
        try:
            db.rollback()
        except Exception:
            raise ReviewError("REVIEW_RESULT_UNCERTAIN", 503) from None
        sqlstate = getattr(error.orig, "sqlstate", "") or ""
        if error.connection_invalidated or sqlstate.startswith("08") or sqlstate in {"57P01", "57P02", "57P03"}:
            raise ReviewError("REVIEW_RESULT_UNCERTAIN", 503) from None
        # Never propagate SQL, bound financial values, provider output or driver
        # diagnostics to an HTTP response or application log.
        message = getattr(getattr(error.orig, "diag", None), "message_primary", "")
        controlled = message if message.startswith(("REVIEW_", "PROMOTION_", "INVOICE_LINE_", "INVOICE_VERSION_")) and len(message) < 100 else "REVIEW_CONSTRAINT_CONFLICT"
        denial = {"REVIEW_PERMISSION": AuthorizationDenialReason.REQUIRED_PERMISSION_NOT_GRANTED,
                  "REVIEW_ENTITY_AUTHORITY": AuthorizationDenialReason.ACTIVE_LEGAL_ENTITY_SCOPE_REQUIRED,
                  "REVIEW_HUMAN_AUTHORITY": AuthorizationDenialReason.ACTIVE_MEMBERSHIP_REQUIRED}.get(controlled)
        if denial:
            raise AuthorizationDeniedError(denial) from None
        status = 503 if any(part in controlled for part in ("RUNTIME", "CATALOG", "GRANT", "WORKER_AUTHORITY")) else 409
        if controlled == "REVIEW_TOO_LARGE":
            status = 413
        raise ReviewError(controlled, status) from None
    except Exception:
        db.rollback()
        raise


def _access(db, tenant, document_id, permissions):
    require_permissions(db, tenant, permissions)
    establish_validated_tenant_context(db, tenant.organization_id)
    if db.get_bind().dialect.name != "postgresql":
        raise ReviewError("REVIEW_POSTGRESQL_REQUIRED", 503)
    db.execute(text("SELECT public.review_runtime()"))
    _authorize(db, tenant, document_id)
    return db.scalar(select(OrganizationMembership).where(
        OrganizationMembership.organization_id == tenant.organization_id,
        OrganizationMembership.user_id == tenant.user_id,
    ))


def _document_lock(db, tenant, document_id):
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:name,0))"),
               {"name": f"intake-document:{tenant.organization_id}:{document_id}"})


def _head(db, tenant, document_id, *, lock=False):
    query = select(DocumentReview).where(DocumentReview.organization_id == tenant.organization_id,
                                         DocumentReview.document_id == document_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return db.scalar(query)


def _revision(db, tenant, revision_id):
    result = db.scalar(select(DocumentReviewRevision).where(
        DocumentReviewRevision.id == revision_id, DocumentReviewRevision.organization_id == tenant.organization_id))
    if result is None:
        raise ResourceNotFoundError("Review revision unavailable.")
    return result


def _attempt(db, tenant, document_id, attempt_id):
    result = db.scalar(select(DocumentUnderstandingAttempt).where(
        DocumentUnderstandingAttempt.run_id == attempt_id,
        DocumentUnderstandingAttempt.organization_id == tenant.organization_id,
        DocumentUnderstandingAttempt.document_id == document_id))
    if result is None or result.outcome not in {"CANDIDATES", "NEEDS_REVIEW", "UNREADABLE"}:
        raise ReviewError("REVIEW_SOURCE_UNAVAILABLE")
    return result


def _context(db, tenant, snapshot):
    entity = snapshot.get("legal_entity_id")
    if entity:
        require_legal_entity_scope(db, tenant, UUID(entity))
    if snapshot.get("target_invoice_id"):
        require_permissions(db, tenant, [P.INVOICE_READ])
        invoice = authorize_invoice_evidence_access(db, organization_id=tenant.organization_id,
            actor_user_id=tenant.user_id, invoice_id=UUID(snapshot["target_invoice_id"]))
        if invoice.legal_entity_id != (UUID(entity) if entity else None):
            raise ReviewError("REVIEW_TARGET_ENTITY_MISMATCH")
        return invoice
    return None


def _key(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 128 or any(ord(c) < 32 for c in value):
        raise ReviewError("REVIEW_IDEMPOTENCY_KEY", 400)
    return value.strip()


def _expected(head, expected):
    if head.row_version != expected:
        raise ReviewError("REVIEW_STALE", 412)


def revision_intent(*, operation, document_id, actor_user_id, source_attempt_id, baseline_version_id, expected_row_version, snapshot, expected_invoice_row_version=None):
    return dict(operation=operation, document_id=str(document_id), actor_user_id=str(actor_user_id),
        source_attempt_id=str(source_attempt_id), baseline_version_id=str(baseline_version_id) if baseline_version_id else None,
        expected_row_version=expected_row_version, expected_invoice_row_version=expected_invoice_row_version, snapshot=snapshot)


def _readiness(db, revision):
    attempt = db.get(DocumentUnderstandingAttempt, revision.source_attempt_id)
    return db.scalar(text("SELECT public.review_readiness(CAST(:snapshot AS jsonb),:code)"),
        {"snapshot": json.dumps(revision.snapshot), "code": attempt.code})


def _receipt(p):
    return dict(id=str(p.id), document_id=str(p.document_id), review_revision_id=str(p.review_revision_id),
        invoice_id=str(p.invoice_id), invoice_version_id=str(p.invoice_version_id),
        predecessor_version_id=str(p.predecessor_version_id) if p.predecessor_version_id else None,
        actor_user_id=str(p.actor_user_id), membership_id=str(p.membership_id), created_at=p.created_at.isoformat(),
        event_kind="INVOICE_VERSION_PROMOTED", event_version=1)


def _projection(db, tenant, document_id, head):
    machine = read_understanding(db, tenant=tenant, document_id=document_id)
    if head is None:
        return dict(document_id=str(document_id), state="NEEDS_REVIEW", row_version=None, revision=None,
                    machine=machine, promotion=None, readiness=None, invoice_id=None)
    revision = _revision(db, tenant, head.current_revision_id)
    latest_attempt_id = machine.get("attempt_id")
    if latest_attempt_id != str(revision.source_attempt_id):
        machine = read_understanding(db, tenant=tenant, document_id=document_id, attempt_id=revision.source_attempt_id)
    target = _context(db, tenant, revision.snapshot)
    promoted = db.scalar(select(DocumentPromotion).where(DocumentPromotion.review_revision_id == revision.id,
                                                         DocumentPromotion.organization_id == tenant.organization_id))
    readiness = _readiness(db, revision)
    state = "PROMOTED" if promoted else "REVIEWED_NON_INVOICE" if revision.snapshot["classification"] in {"OTHER", "SUPPORTING_DOCUMENT"} else "READY_TO_PROMOTE" if readiness["ready"] else "IN_REVIEW"
    invoice = target or (db.get(Invoice, head.invoice_id) if head.invoice_id else None)
    if invoice and not head.invoice_id and invoice.status not in ELIGIBLE_STATUSES:
        raise ReviewError("REVIEW_TARGET_INELIGIBLE")
    target_stale = bool(invoice and revision.baseline_version_id != invoice.current_version_id)
    return dict(document_id=str(document_id), review_id=str(head.id), row_version=head.row_version, state=state,
        invoice_id=str(head.invoice_id) if head.invoice_id else None,
        invoice_row_version=invoice.row_version if invoice else None,
        target_invoice_id=str(invoice.id) if invoice else None,
        target_invoice_row_version=invoice.row_version if invoice else None,
        target_invoice_current_version_id=str(invoice.current_version_id) if invoice else None,
        target_invoice_baseline_stale=target_stale,
        can_reconcile_target=bool(not head.invoice_id and invoice and target_stale),
        can_reopen=bool(promoted and invoice and invoice.status in ELIGIBLE_STATUSES),
        revision=dict(id=str(revision.id), number=revision.revision_number, source_attempt_id=str(revision.source_attempt_id),
            baseline_version_id=str(revision.baseline_version_id) if revision.baseline_version_id else None,
            actor_user_id=str(revision.actor_user_id), membership_id=str(revision.membership_id),
            created_at=revision.created_at.isoformat(), snapshot_sha256=revision.snapshot_sha256, snapshot=revision.snapshot),
        machine=machine, source_attempt_changed=latest_attempt_id != str(revision.source_attempt_id),
        promotion=_receipt(promoted) if promoted else None, readiness=readiness)


def read_review(db, *, tenant, document_id):
    _access(db, tenant, document_id, [P.DOCUMENT_READ, P.INVOICE_REVIEW])
    return _projection(db, tenant, document_id, _head(db, tenant, document_id))


def review_queue(db, *, tenant, limit=50, offset=0):
    require_permissions(db, tenant, [P.DOCUMENT_READ, P.INVOICE_REVIEW])
    establish_validated_tenant_context(db, tenant.organization_id)
    db.execute(text("SELECT public.review_runtime()"))
    candidates = db.scalars(select(Document).join(DocumentUnderstandingState,
        (DocumentUnderstandingState.document_id == Document.id) & (DocumentUnderstandingState.organization_id == Document.organization_id))
        .where(Document.organization_id == tenant.organization_id,
               DocumentUnderstandingState.outcome.in_(["CANDIDATES", "NEEDS_REVIEW", "UNREADABLE"]),
               text("public.review_released(documents.id, documents.organization_id)"))
        .order_by(Document.created_at, Document.id).offset(offset).limit(min(limit * 5, 500))).all()
    items = []
    scanned = 0
    from app.services.authorization import AuthorizationDeniedError
    for document in candidates:
        scanned += 1
        try:
            _authorize(db, tenant, document.id)
            head = _head(db, tenant, document.id)
            revision = _revision(db, tenant, head.current_revision_id) if head else None
            if revision:
                _context(db, tenant, revision.snapshot)
            promoted = head and db.scalar(select(DocumentPromotion.id).where(DocumentPromotion.review_revision_id == head.current_revision_id))
            state = "PROMOTED" if promoted else "REVIEWED_NON_INVOICE" if revision and revision.snapshot["classification"] in {"OTHER", "SUPPORTING_DOCUMENT"} else "IN_REVIEW" if head else "NEEDS_REVIEW"
            items.append(dict(document_id=str(document.id), filename=document.original_filename, state=state))
        except AuthorizationDeniedError:
            continue
        if len(items) == limit:
            break
    more = scanned < len(candidates) or len(candidates) == min(limit * 5, 500)
    return dict(items=items, next_offset=offset + scanned if more else None)


def _machine_snapshot(db, tenant, document_id, attempt, target=None):
    fields = db.scalars(select(ExtractionField).where(ExtractionField.understanding_run_id == attempt.run_id,
        ExtractionField.organization_id == tenant.organization_id).order_by(ExtractionField.line_position.nulls_first(), ExtractionField.field_name)).all()
    headers = {name: ReviewedValue() for name in HEADER_COLUMNS}
    rows = {}
    for f in fields:
        if f.field_name == "bank_details":
            continue
        value = ReviewedValue(value=f.normalized_value_json, state="RESOLVED" if f.candidate_status == "EXTRACTED" else f.candidate_status,
            basis="MACHINE_CANDIDATE", source_field_id=f.id,
            evidence_ids=list(db.scalars(select(EvidenceAnchor.id).where(EvidenceAnchor.extraction_field_id == f.id,
                EvidenceAnchor.organization_id == tenant.organization_id).order_by(EvidenceAnchor.anchor_position))))
        if f.line_position is None:
            headers[f.field_name] = value
        else:
            rows.setdefault(f.line_position, {})[f.field_name] = value
    return ReviewSnapshot(classification=attempt.classification, headers=headers,
        target_invoice_id=target.id if target else None, vendor_id=None,
        legal_entity_id=target.legal_entity_id if target else None,
        lines=[ReviewLine(id=uuid5(NAMESPACE_URL, f"review:{attempt.run_id}:{pos}"), origin="MACHINE",
            source_line_position=pos, disposition="UNRESOLVED", fields=values) for pos, values in sorted(rows.items())])


def _save_revision(db, *, tenant, member, head, snapshot, source_attempt_id, baseline_version_id, operation, expected, key, expected_invoice=None):
    previous = _revision(db, tenant, head.current_revision_id) if operation != "INITIALIZE" else None
    revision_id = uuid4()
    changed_headers = sorted(name for name in HEADER_COLUMNS if previous is None or previous.snapshot["headers"][name] != snapshot["headers"][name])
    previous_lines = {line["id"]: line for line in previous.snapshot["lines"]} if previous else {}
    line_changes = dict(
        added=sum(line["id"] not in previous_lines for line in snapshot["lines"]),
        edited=sum(line["id"] in previous_lines and line != previous_lines[line["id"]] for line in snapshot["lines"]),
        excluded=sum(line["disposition"] == "EXCLUDED_BY_HUMAN" and previous_lines.get(line["id"], {}).get("disposition") != "EXCLUDED_BY_HUMAN" for line in snapshot["lines"]),
    )
    audit = record_audit_event(db, organization_id=tenant.organization_id, actor_user_id=tenant.user_id,
        event_type="document.review_" + operation.lower(), entity_type="document_review_revision", entity_id=revision_id,
        metadata={"review_id": str(head.id), "changed_headers": changed_headers,
            "line_changes": line_changes,
            "line_counts": {state: sum(line["disposition"] == state for line in snapshot["lines"]) for state in ("INCLUDED", "EXCLUDED_BY_HUMAN", "UNRESOLVED")},
            "classification_changed": previous is not None and previous.snapshot["classification"] != snapshot["classification"],
            **allowed_human_authorization_metadata(P.DOCUMENT_READ, P.INVOICE_CORRECT)})
    db.flush()
    revision = DocumentReviewRevision(id=revision_id, organization_id=tenant.organization_id, document_id=head.document_id,
        review_id=head.id, revision_number=previous.revision_number + 1 if previous else 1,
        predecessor_id=previous.id if previous else None, source_attempt_id=source_attempt_id,
        baseline_version_id=baseline_version_id, actor_user_id=tenant.user_id, membership_id=member.id,
        operation=operation, expected_row_version=expected, expected_invoice_row_version=expected_invoice,
        idempotency_key=key, snapshot=snapshot, audit_event_id=audit.id)
    db.add(revision)
    db.flush()
    if previous:
        head.current_revision_id = revision.id
        head.row_version += 1
        db.flush()
    return revision


def initialize_review(db, *, tenant, document_id, payload: InitializeReview, key):
    with _command(db):
        member = _access(db, tenant, document_id, [P.DOCUMENT_READ, P.INVOICE_CORRECT])
        _document_lock(db, tenant, document_id)
        key = _key(key)
        head = _head(db, tenant, document_id, lock=True)
        if head:
            prior = db.scalar(select(DocumentReviewRevision).where(DocumentReviewRevision.organization_id == tenant.organization_id,
                DocumentReviewRevision.actor_user_id == tenant.user_id, DocumentReviewRevision.operation == "INITIALIZE",
                DocumentReviewRevision.idempotency_key == key))
            if prior and prior.document_id == document_id and prior.source_attempt_id == payload.source_attempt_id and prior.snapshot.get("target_invoice_id") == (str(payload.target_invoice_id) if payload.target_invoice_id else None):
                return _projection(db, tenant, document_id, head)
            raise ReviewError("REVIEW_ALREADY_INITIALIZED")
        attempt = _attempt(db, tenant, document_id, payload.source_attempt_id)
        target, version = (None, None)
        if payload.target_invoice_id:
            require_permissions(db, tenant, [P.INVOICE_READ])
            target = authorize_invoice_evidence_access(db, organization_id=tenant.organization_id,
                actor_user_id=tenant.user_id, invoice_id=payload.target_invoice_id)
            version = db.get(InvoiceVersion, target.current_version_id)
            if version is None or target.status not in ELIGIBLE_STATUSES:
                raise ReviewError("REVIEW_TARGET_INELIGIBLE")
        snapshot = _machine_snapshot(db, tenant, document_id, attempt, target).model_dump(mode="json")
        revision_id = uuid4()
        head = DocumentReview(id=uuid4(), organization_id=tenant.organization_id, document_id=document_id,
                              current_revision_id=revision_id, row_version=1)
        db.add(head)
        db.flush()
        # The head's forward reference is deferred until this complete revision exists.
        audit = record_audit_event(db, organization_id=tenant.organization_id, actor_user_id=tenant.user_id,
            event_type="document.review_initialize", entity_type="document_review_revision", entity_id=revision_id,
            metadata={"review_id": str(head.id), **allowed_human_authorization_metadata(P.DOCUMENT_READ, P.INVOICE_CORRECT)})
        db.flush()
        db.add(DocumentReviewRevision(id=revision_id, organization_id=tenant.organization_id, document_id=document_id,
            review_id=head.id, revision_number=1, source_attempt_id=attempt.run_id, baseline_version_id=version.id if version else None,
            actor_user_id=tenant.user_id, membership_id=member.id, operation="INITIALIZE", idempotency_key=key,
            snapshot=snapshot, audit_event_id=audit.id))
        db.flush()
        result = _projection(db, tenant, document_id, head)
        db.commit()
        return result


def save_review(db, *, tenant, document_id, payload, expected, key):
    with _command(db):
        member = _access(db, tenant, document_id, [P.DOCUMENT_READ, P.INVOICE_CORRECT])
        _document_lock(db, tenant, document_id)
        head = _head(db, tenant, document_id, lock=True)
        if head is None:
            raise ResourceNotFoundError("Review unavailable.")
        current = _revision(db, tenant, head.current_revision_id)
        _context(db, tenant, current.snapshot)
        snapshot = payload.snapshot.model_dump(mode="json")
        _context(db, tenant, snapshot)
        key = _key(key)
        intent = revision_intent(operation="SAVE", document_id=document_id, actor_user_id=tenant.user_id,
            source_attempt_id=payload.source_attempt_id, baseline_version_id=current.baseline_version_id,
            expected_row_version=expected, snapshot=snapshot)
        prior = db.scalar(select(DocumentReviewRevision).where(DocumentReviewRevision.organization_id == tenant.organization_id,
            DocumentReviewRevision.actor_user_id == tenant.user_id, DocumentReviewRevision.operation == "SAVE", DocumentReviewRevision.idempotency_key == key))
        if prior:
            if prior.request_sha256 != fingerprint(intent):
                raise ReviewError("REVIEW_IDEMPOTENCY_CONFLICT")
            return _projection(db, tenant, document_id, head)
        _expected(head, expected)
        _attempt(db, tenant, document_id, payload.source_attempt_id)
        _save_revision(db, tenant=tenant, member=member, head=head, snapshot=snapshot,
            source_attempt_id=payload.source_attempt_id, baseline_version_id=current.baseline_version_id,
            operation="SAVE", expected=expected, key=key)
        result = _projection(db, tenant, document_id, head)
        db.commit()
        return result


def review_history(db, *, tenant, document_id, revision_id=None, limit=20, offset=0):
    _access(db, tenant, document_id, [P.DOCUMENT_READ, P.INVOICE_REVIEW])
    head = _head(db, tenant, document_id)
    if head is None:
        raise ResourceNotFoundError("Review unavailable.")
    _context(db, tenant, _revision(db, tenant, head.current_revision_id).snapshot)
    query = select(DocumentReviewRevision).where(DocumentReviewRevision.review_id == head.id,
        DocumentReviewRevision.organization_id == tenant.organization_id)
    if revision_id:
        revision = db.scalar(query.where(DocumentReviewRevision.id == revision_id))
        if revision is None:
            raise ResourceNotFoundError("Revision unavailable.")
        _context(db, tenant, revision.snapshot)
        return dict(id=str(revision.id), number=revision.revision_number, actor_user_id=str(revision.actor_user_id),
                    membership_id=str(revision.membership_id), source_attempt_id=str(revision.source_attempt_id),
                    created_at=revision.created_at.isoformat(), snapshot=revision.snapshot, snapshot_sha256=revision.snapshot_sha256)
    revisions = db.scalars(query.order_by(DocumentReviewRevision.revision_number.desc()).offset(offset).limit(limit)).all()
    items = []
    from app.services.authorization import AuthorizationDeniedError
    for revision in revisions:
        try:
            _context(db, tenant, revision.snapshot)
        except AuthorizationDeniedError:
            continue
        promoted = db.scalar(select(DocumentPromotion).where(DocumentPromotion.review_revision_id == revision.id))
        items.append(dict(id=str(revision.id), number=revision.revision_number, actor_user_id=str(revision.actor_user_id),
            created_at=revision.created_at.isoformat(), operation=revision.operation, promotion=_receipt(promoted) if promoted else None))
    return items


def reopen_review(db, *, tenant, document_id, payload, expected, key):
    with _command(db):
        member = _access(db, tenant, document_id, [P.DOCUMENT_READ, P.INVOICE_CORRECT, P.INVOICE_READ])
        _document_lock(db, tenant, document_id)
        head = _head(db, tenant, document_id, lock=True)
        if head is None:
            raise ReviewError("REVIEW_NOT_PROMOTED")
        current = _revision(db, tenant, head.current_revision_id)
        _context(db, tenant, current.snapshot)
        target_id = head.invoice_id or (UUID(current.snapshot["target_invoice_id"]) if current.snapshot.get("target_invoice_id") else None)
        if target_id is None:
            raise ReviewError("REVIEW_NOT_PROMOTED")
        key = _key(key)
        prior = db.scalar(select(DocumentReviewRevision).where(DocumentReviewRevision.organization_id == tenant.organization_id,
            DocumentReviewRevision.actor_user_id == tenant.user_id, DocumentReviewRevision.operation == "REOPEN", DocumentReviewRevision.idempotency_key == key))
        if prior:
            if prior.review_id != head.id or prior.expected_row_version != expected or prior.expected_invoice_row_version != payload.expected_invoice_row_version:
                raise ReviewError("REVIEW_IDEMPOTENCY_CONFLICT")
            return _projection(db, tenant, document_id, head)
        _expected(head, expected)
        invoice, version = lock_invoice_with_current_version(db, organization_id=tenant.organization_id, invoice_id=target_id)
        if invoice.row_version != payload.expected_invoice_row_version:
            raise ReviewError("REVIEW_INVOICE_STALE", 412)
        if invoice.status not in ELIGIBLE_STATUSES:
            raise ReviewError("REVIEW_REOPEN_INELIGIBLE")
        import copy
        snapshot = copy.deepcopy(current.snapshot)
        snapshot.update(target_invoice_id=str(invoice.id), vendor_id=str(version.vendor_id),
            legal_entity_id=str(invoice.legal_entity_id) if invoice.legal_entity_id else None)
        def authoritative(value):
            return ReviewedValue(value=str(value) if value is not None else None,
                state="RESOLVED" if value is not None else "MISSING", basis="EXISTING_AUTHORITY").model_dump(mode="json")
        snapshot["headers"] = {name: authoritative(getattr(version, column)) for name, column in HEADER_COLUMNS.items()}
        lines = list(db.scalars(select(InvoiceLineVersion).where(InvoiceLineVersion.invoice_version_id == version.id,
            InvoiceLineVersion.organization_id == tenant.organization_id).order_by(InvoiceLineVersion.line_position)))
        included = [line for line in snapshot["lines"] if line["disposition"] == "INCLUDED"]
        for position, line in enumerate(lines):
            if position < len(included):
                reviewed = included[position]
            else:
                reviewed = dict(id=str(uuid4()), origin="BASELINE", source_line_position=None,
                                disposition="INCLUDED", baseline_line_id=None)
                snapshot["lines"].append(reviewed)
            reviewed["baseline_line_id"] = str(line.id)
            reviewed["fields"] = {name: authoritative(getattr(line, column)) for name, column in LINE_COLUMNS.items()}
        for reviewed in included[len(lines):]:
            reviewed["disposition"] = "EXCLUDED_BY_HUMAN"
        snapshot = ReviewSnapshot.model_validate(snapshot).model_dump(mode="json")
        _save_revision(db, tenant=tenant, member=member, head=head, snapshot=snapshot,
            source_attempt_id=current.source_attempt_id, baseline_version_id=version.id,
            operation="REOPEN", expected=expected, key=key, expected_invoice=payload.expected_invoice_row_version)
        result = _projection(db, tenant, document_id, head)
        db.commit()
        return result


def _typed(name, value):
    if value is None:
        return None
    if name in MONEY_FIELDS or name in SIX_DECIMAL_FIELDS:
        return Decimal(value)
    if name in {"invoice_date", "due_date"}:
        return date.fromisoformat(value)
    return value


def promote_review(db, *, tenant, document_id, payload, expected, key):
    with _command(db):
        member = _access(db, tenant, document_id, [P.DOCUMENT_READ, P.INVOICE_CORRECT])
        _document_lock(db, tenant, document_id)
        head = _head(db, tenant, document_id, lock=True)
        if head is None:
            raise ResourceNotFoundError("Review unavailable.")
        current = _revision(db, tenant, head.current_revision_id)
        _context(db, tenant, current.snapshot)
        key = _key(key)
        intent = dict(document_id=str(document_id), actor_user_id=str(tenant.user_id),
            review_revision_id=str(payload.review_revision_id), expected_row_version=expected,
            expected_invoice_row_version=payload.expected_invoice_row_version, reason=payload.reason)
        prior = db.scalar(select(DocumentPromotion).where(DocumentPromotion.organization_id == tenant.organization_id,
            DocumentPromotion.actor_user_id == tenant.user_id, DocumentPromotion.idempotency_key == key))
        if prior:
            if prior.request_sha256 != fingerprint(intent):
                raise ReviewError("REVIEW_IDEMPOTENCY_CONFLICT")
            _promotion_permission(db, tenant, creating=prior.predecessor_version_id is None)
            return _receipt(prior)
        _expected(head, expected)
        if current.id != payload.review_revision_id:
            raise ReviewError("REVIEW_STALE", 412)
        if db.scalar(select(DocumentPromotion.id).where(DocumentPromotion.review_revision_id == current.id,
            DocumentPromotion.organization_id == tenant.organization_id)):
            raise ReviewError("REVIEW_ALREADY_PROMOTED")
        if not _readiness(db, current)["ready"]:
            raise ReviewError("PROMOTION_NOT_READY")
        s = current.snapshot
        target_id = head.invoice_id or (UUID(s["target_invoice_id"]) if s["target_invoice_id"] else None)
        previous = None
        if target_id:
            _promotion_permission(db, tenant, creating=False)
            if payload.expected_invoice_row_version is None:
                raise ReviewError("REVIEW_INVOICE_PRECONDITION_REQUIRED", 428)
            invoice, previous = lock_invoice_with_current_version(db, organization_id=tenant.organization_id, invoice_id=target_id)
            if invoice.row_version != payload.expected_invoice_row_version or current.baseline_version_id != previous.id:
                raise ReviewError("REVIEW_INVOICE_STALE", 412)
            if invoice.status not in ELIGIBLE_STATUSES:
                raise ReviewError("REVIEW_TARGET_INELIGIBLE")
        else:
            _promotion_permission(db, tenant, creating=True)
            if payload.expected_invoice_row_version is not None:
                raise ReviewError("REVIEW_UNEXPECTED_INVOICE_TOKEN")
            invoice = Invoice(id=uuid4(), organization_id=tenant.organization_id, vendor_id=UUID(s["vendor_id"]),
                legal_entity_id=UUID(s["legal_entity_id"]) if s["legal_entity_id"] else None,
                status=InvoiceStatus.NEEDS_REVIEW, row_version=1)
            db.add(invoice)
            db.flush()
        values = {column: _typed(name, s["headers"][name]["value"]) for name, column in HEADER_COLUMNS.items()}
        version = InvoiceVersion(id=uuid4(), organization_id=tenant.organization_id, invoice_id=invoice.id,
            version_number=previous.version_number + 1 if previous else 1,
            supersedes_version_id=previous.id if previous else None, origin="PROMOTION", vendor_id=UUID(s["vendor_id"]),
            source_review_revision_id=current.id, created_by_actor_type="HUMAN", created_by_user_id=tenant.user_id,
            reason=payload.reason, **values)
        db.add(version)
        db.flush()
        mapping = []
        for line in s["lines"]:
            if line["disposition"] != "INCLUDED":
                continue
            position, line_id = len(mapping) + 1, uuid4()
            db.add(InvoiceLineVersion(id=line_id, organization_id=tenant.organization_id, invoice_version_id=version.id,
                line_position=position, **{column: _typed(name, line["fields"][name]["value"]) for name, column in LINE_COLUMNS.items()}))
            mapping.append(dict(review_line_id=line["id"], line_version_id=str(line_id), position=position))
        db.flush()
        receipt_id = uuid4()
        required = [P.DOCUMENT_READ, P.INVOICE_CORRECT, P.INVOICE_READ if previous else P.INVOICE_CREATE]
        audit = record_audit_event(db, organization_id=tenant.organization_id, actor_user_id=tenant.user_id,
            event_type="document.promoted", entity_type="document_promotion", entity_id=receipt_id,
            metadata={"review_id": str(head.id), "review_revision_id": str(current.id), "invoice_id": str(invoice.id),
                "invoice_version_id": str(version.id), "line_count": len(mapping),
                "amount_consistency": _readiness(db, current)["amount_consistency"], **allowed_human_authorization_metadata(*required)})
        db.flush()
        receipt = DocumentPromotion(id=receipt_id, organization_id=tenant.organization_id, document_id=document_id,
            review_id=head.id, review_revision_id=current.id, actor_user_id=tenant.user_id, membership_id=member.id,
            idempotency_key=key, expected_row_version=expected, expected_invoice_row_version=payload.expected_invoice_row_version,
            invoice_id=invoice.id, invoice_version_id=version.id, predecessor_version_id=previous.id if previous else None,
            reason=payload.reason, line_mapping=mapping, audit_event_id=audit.id)
        db.add(receipt)
        db.flush()
        if not db.scalar(select(DocumentLink.id).where(DocumentLink.document_id == document_id,
            DocumentLink.invoice_id == invoice.id, DocumentLink.organization_id == tenant.organization_id)):
            db.add(DocumentLink(id=uuid4(), organization_id=tenant.organization_id, document_id=document_id, invoice_id=invoice.id,
                created_by_actor_type="HUMAN", created_by_user_id=tenant.user_id))
            db.flush()
        invoice.current_version_id = version.id
        if previous:
            invoice.row_version += 1
        head.invoice_id = invoice.id
        head.row_version += 1
        db.flush()
        result = _receipt(receipt)
        db.commit()
        return result


def read_invoice_version(db, *, tenant, invoice_id, version_id):
    require_permissions(db, tenant, [P.INVOICE_READ])
    authorize_invoice_evidence_access(db, organization_id=tenant.organization_id, actor_user_id=tenant.user_id, invoice_id=invoice_id)
    version = db.scalar(select(InvoiceVersion).where(InvoiceVersion.id == version_id,
        InvoiceVersion.invoice_id == invoice_id, InvoiceVersion.organization_id == tenant.organization_id))
    if version is None:
        raise ResourceNotFoundError("Invoice version unavailable.")
    lines = db.scalars(select(InvoiceLineVersion).where(InvoiceLineVersion.invoice_version_id == version.id,
        InvoiceLineVersion.organization_id == tenant.organization_id).order_by(InvoiceLineVersion.line_position).limit(201)).all()
    if len(lines) > 200:
        raise ReviewError("REVIEW_TOO_LARGE")
    def display(value):
        return str(value) if value is not None else None
    return dict(id=str(version.id), invoice_id=str(invoice_id), version_number=version.version_number, origin=version.origin,
        vendor_id=str(version.vendor_id), source_review_revision_id=str(version.source_review_revision_id) if version.source_review_revision_id else None,
        headers={name: display(getattr(version, column)) for name, column in HEADER_COLUMNS.items()},
        lines=[dict(id=str(line.id), position=line.line_position,
            fields={name: display(getattr(line, column)) for name, column in LINE_COLUMNS.items()}) for line in lines])
