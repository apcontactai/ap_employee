"""Authorized quarantined intake; no invoice or financial processing authority.

submit_intake owns explicit short commits: reservation, write lease, finalization.
No transaction is held across an upload. A failed/uncertain final commit NEVER
deletes bytes. Fresh authenticated reconciliation checks durable truth first.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re
from tempfile import SpooledTemporaryFile
from typing import BinaryIO
import unicodedata
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.config import Settings
from app.db.session import establish_validated_tenant_context
from app.domain.enums import DocumentSecurityStatus, DocumentSource
from app.domain.intake import DocumentContentIdentity, IntakeAttachment, IntakeStoredObject, IntakeSubmission
from app.domain.models import Document, DocumentLink
from app.domain.permissions import PermissionCode as P
from app.services.authorization import TenantContext, require_permissions
from app.services.errors import ResourceNotFoundError
from app.services.intake_principal import ServiceIntakePrincipal, authorize_service, insert, write
from app.storage.base import DocumentStorage, StoredDocument
from app.storage.structural_validation import StructuralValidationError, validate_structure


class IntakeError(ValueError):
    """Only controlled codes cross the HTTP/logging boundary."""


class IntakeConflict(IntakeError):
    pass


@dataclass
class UploadInput:
    filename: str
    content_type: str | None
    source: BinaryIO


@dataclass
class PreparedUpload:
    filename: str
    claimed_type: str | None
    detected_type: str
    size: int
    digest: str
    source: BinaryIO


def safe_filename(value: str) -> str:
    value = unicodedata.normalize("NFC", value.replace("\\", "/").split("/")[-1])
    value = "".join(c for c in value if not unicodedata.category(c).startswith("C"))
    return value.strip(" .")[:255] or "document"


def prepare_uploads(inputs: list[UploadInput], settings: Settings) -> list[PreparedUpload]:
    if not 1 <= len(inputs) <= settings.intake_max_files:
        raise IntakeError("INTAKE_FILE_COUNT")
    result = []
    total = 0
    try:
        for item in inputs:
            copy = SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b")
            try:
                digest, size = sha256(), 0
                while chunk := item.source.read(64 * 1024):
                    size += len(chunk)
                    total += len(chunk)
                    if size > settings.max_document_size_bytes or total > settings.intake_max_total_bytes:
                        raise IntakeError("INTAKE_SIZE_LIMIT")
                    digest.update(chunk)
                    copy.write(chunk)
                if size == 0:
                    raise IntakeError("INTAKE_EMPTY_FILE")
                try:
                    detected = validate_structure(copy)
                except StructuralValidationError as error:
                    raise IntakeError(str(error)) from None
                claimed = item.content_type.lower().strip() if item.content_type else None
                if claimed and claimed not in (detected, "application/octet-stream"):
                    raise IntakeError("INTAKE_CONTENT_TYPE_MISMATCH")
                filename = safe_filename(item.filename)
                extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
                if extension and extension not in {"application/pdf": {"pdf"}, "image/png": {"png"}, "image/jpeg": {"jpg", "jpeg"}}[detected]:
                    raise IntakeError("INTAKE_EXTENSION_MISMATCH")
                copy.seek(0)
                result.append(PreparedUpload(filename, claimed, detected, size, digest.hexdigest(), copy))
            except BaseException:
                copy.close()
                raise
        return result
    except BaseException:
        for item in result:
            item.source.close()
        raise


def _authorize(db: Session, tenant: TenantContext, permission=P.DOCUMENT_UPLOAD):
    if isinstance(tenant, ServiceIntakePrincipal):
        authorize_service(db, tenant)
        return
    require_permissions(db, tenant, [permission])
    establish_validated_tenant_context(db, tenant.organization_id)


def _audit(db, tenant, code, identity, **metadata):
    if isinstance(tenant, ServiceIntakePrincipal):
        write(db, tenant, "audit", {"code": code, "id": identity, "metadata": metadata})
        return
    record_audit_event(db, organization_id=tenant.organization_id, actor_user_id=tenant.user_id,
                       event_type="intake." + code, entity_type="intake", entity_id=identity,
                       metadata={"actor_type": "HUMAN", **metadata})


def _now(db):
    return db.scalar(select(func.clock_timestamp())) if db.get_bind().dialect.name == "postgresql" else datetime.now(timezone.utc)


def _locked(db, tenant, model, identity, *, skip_locked=False):
    query = select(model).where(model.id == identity, model.organization_id == tenant.organization_id)
    if isinstance(tenant, ServiceIntakePrincipal):
        acquired = write(db, tenant, "lock", {"table": model.__tablename__, "id": identity, "skip": skip_locked})
        return db.scalar(query) if acquired else None
    return db.scalar(query.with_for_update(skip_locked=skip_locked))


def _request_digest(prepared):
    return sha256(json.dumps([[p.filename, p.claimed_type, p.detected_type, p.size, p.digest] for p in prepared],
                             ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def _reserve(db, tenant, key, channel, prepared, metadata=None):
    _authorize(db, tenant)
    service = isinstance(tenant, ServiceIntakePrincipal)
    allowed = ("EMAIL",) if service and tenant.purpose == "EMAIL_INTAKE" else ("API",) if service else ("WEB", "API")
    if channel not in allowed or not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key):
        raise IntakeError("INTAKE_REQUEST_INVALID")
    digest = _request_digest(prepared)
    metadata = metadata or {}
    if metadata and (not service or channel != "API" or set(metadata) - {"source_system", "external_reference"}):
        raise IntakeError("INTAKE_REQUEST_INVALID")
    for name, limit in (("source_system", 80), ("external_reference", 128)):
        if name in metadata and (not isinstance(metadata[name], str) or len(metadata[name]) > limit
                or any(unicodedata.category(c).startswith("C") for c in metadata[name])):
            raise IntakeError("INTAKE_REQUEST_INVALID")
    if service:
        digest = sha256(json.dumps([digest, metadata], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        actor_scope = (IntakeSubmission.inbound_message_id == tenant.inbound_message_id) if channel == "EMAIL" else (
            (IntakeSubmission.service_identity_id == tenant.service_identity_id) & (IntakeSubmission.idempotency_key == key))
    else:
        actor_scope = (IntakeSubmission.user_id == tenant.user_id) & (IntakeSubmission.idempotency_key == key)
    where = (IntakeSubmission.organization_id == tenant.organization_id, actor_scope, IntakeSubmission.channel == channel)
    submission = db.scalar(select(IntakeSubmission).where(*where))
    replayed = submission is not None
    if submission is None:
        try:
            with db.begin_nested():
                actor = {"user_id": tenant.user_id} if not service else {"user_id": None,
                    "service_identity_id": tenant.service_identity_id, "inbound_message_id": tenant.inbound_message_id, **metadata}
                submission = IntakeSubmission(organization_id=tenant.organization_id, **actor,
                    channel=channel, origin="INTEGRATION" if service else "HUMAN", idempotency_key=key, request_sha256=digest,
                    correlation_id=uuid4(), attachment_count=len(prepared))
                submission = insert(db, tenant, submission)
                for ordinal, p in enumerate(prepared, 1):
                    insert(db, tenant, IntakeAttachment(organization_id=tenant.organization_id, submission_id=submission.id,
                        ordinal=ordinal, filename=p.filename, claimed_content_type=p.claimed_type,
                        detected_content_type=p.detected_type, content_sha256=p.digest, size_bytes=p.size))
                _audit(db, tenant, "reserved", submission.id, attachment_count=len(prepared), channel=channel)
                db.flush()
        except IntegrityError:
            replayed = True
            submission = db.scalar(select(IntakeSubmission).where(*where))
            if submission is None:
                raise
    if submission.request_sha256 != digest:
        if service:
            _audit(db, tenant, "conflict", submission.id)
            db.commit()  # Persist a bounded service-command denial, no business write.
        raise IntakeConflict("INTAKE_IDEMPOTENCY_CONFLICT")
    identity = submission.id
    if service and replayed:
        _audit(db, tenant, "replayed", identity)
    db.commit()  # Explicit durable reservation before any quarantine object write.
    return identity


def _lease(db, tenant, attachment_id):
    _authorize(db, tenant)
    attachment = _locked(db, tenant, IntakeAttachment, attachment_id)
    if attachment.document_id:
        db.commit()
        return None
    active = db.scalar(select(IntakeStoredObject).where(IntakeStoredObject.attachment_id == attachment.id,
        IntakeStoredObject.state == "UPLOADING"))
    if active is not None:
        db.commit()  # Reconciliation fences expired writers; never overwrite their key.
        return None
    now = _now(db)
    upload = IntakeStoredObject(id=uuid4(), organization_id=tenant.organization_id, attachment_id=attachment.id,
        state="UPLOADING", lease_token=uuid4(), lease_expires_at=now + timedelta(minutes=5))
    upload = insert(db, tenant, upload)
    result = (upload.id, upload.lease_token)
    db.commit()
    return result


def _finish_object(upload, state, now, code=None, *, db=None, tenant=None):
    if isinstance(tenant, ServiceIntakePrincipal):
        write(db, tenant, "finish_object", {"id": upload.id, "state": state, "failure_code": code,
            "finished_at": now, "cleanup_checked_at": now if state == "CLEANED" else None})
        db.refresh(upload)
        return
    upload.state, upload.failure_code, upload.finished_at = state, code, now
    upload.lease_token = upload.lease_expires_at = None
    if state == "CLEANED":
        upload.cleanup_checked_at = now


def _finalize(db, storage, tenant, attachment_id, object_id, token, stored):
    _authorize(db, tenant)
    # Canonical order: attachment -> its upload -> tenant/digest advisory lock.
    attachment = _locked(db, tenant, IntakeAttachment, attachment_id)
    upload = _locked(db, tenant, IntakeStoredObject, object_id)
    now = _now(db)
    deadline = upload.lease_expires_at
    if deadline and deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=timezone.utc)
    if upload.state != "UPLOADING" or upload.lease_token != token or deadline <= now or attachment.document_id:
        raise IntakeError("INTAKE_UPLOAD_FENCED")
    reference = f"{tenant.organization_id}/{object_id}"
    if (stored.storage_reference, stored.size_bytes, stored.content_sha256) != (reference, attachment.size_bytes, attachment.content_sha256):
        raise IntakeError("INTAKE_STORAGE_INTEGRITY")
    lock = int.from_bytes(sha256(f"{tenant.organization_id}:{attachment.content_sha256}:{attachment.size_bytes}".encode()).digest()[:8], "big", signed=True)
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock})
    identity = db.scalar(select(DocumentContentIdentity).where(DocumentContentIdentity.organization_id == tenant.organization_id,
        DocumentContentIdentity.content_sha256 == attachment.content_sha256, DocumentContentIdentity.size_bytes == attachment.size_bytes))
    reused = identity is not None
    if identity is None:
        # Existing proven hash is a candidate, never retroactively hash legacy bytes.
        historical = db.scalars(select(Document).where(Document.organization_id == tenant.organization_id,
            Document.content_sha256 == attachment.content_sha256, Document.size_bytes == attachment.size_bytes).limit(2)).all()
        if len(historical) > 1:
            raise IntakeError("INTAKE_HISTORICAL_AMBIGUITY")
        if historical:
            document = historical[0]
            # Canonicalizing an already invoice-linked legacy document would
            # mix new quarantined intake with a preexisting executable evidence
            # path. Preserve that history; require later explicit review.
            linked = (write(db, tenant, "document_linked", {"id": document.id}) if isinstance(tenant, ServiceIntakePrincipal)
                else db.scalar(select(DocumentLink.id).where(DocumentLink.organization_id == tenant.organization_id,
                    DocumentLink.document_id == document.id).limit(1)) is not None)
            if linked:
                raise IntakeError("INTAKE_HISTORICAL_AMBIGUITY")
            old = storage.inspect(document.storage_reference)
            if (old.size_bytes, old.content_sha256) != (attachment.size_bytes, attachment.content_sha256):
                raise IntakeError("INTAKE_STORAGE_INTEGRITY")
            reused = True
        else:
            service = isinstance(tenant, ServiceIntakePrincipal)
            source = DocumentSource.EMAIL if service and tenant.purpose == "EMAIL_INTAKE" else DocumentSource.API_INTEGRATION if service else DocumentSource.MANUAL_UPLOAD
            document = Document(id=uuid4(), organization_id=tenant.organization_id, original_filename=attachment.filename,
                content_type=attachment.detected_content_type, size_bytes=attachment.size_bytes, storage_reference=reference,
                content_sha256=attachment.content_sha256, source=source,
                security_status=DocumentSecurityStatus.UNASSESSED, created_by_actor_type="INTEGRATION" if service else "HUMAN",
                created_by_user_id=None if service else tenant.user_id)
            document = insert(db, tenant, document)
        identity = DocumentContentIdentity(organization_id=tenant.organization_id, content_sha256=attachment.content_sha256,
            size_bytes=attachment.size_bytes, document_id=document.id)
        identity = insert(db, tenant, identity)
    else:
        document = db.get(Document, identity.document_id)
        verified = storage.inspect(document.storage_reference)
        if (verified.size_bytes, verified.content_sha256) != (attachment.size_bytes, attachment.content_sha256):
            raise IntakeError("INTAKE_STORAGE_INTEGRITY")
    if isinstance(tenant, ServiceIntakePrincipal):
        write(db, tenant, "bind_attachment", {"id": attachment.id, "document_id": identity.document_id})
        db.refresh(attachment)
    else:
        attachment.document_id = identity.document_id
        db.flush()
    _finish_object(upload, "ORPHAN" if reused else "REFERENCED", _now(db), "DUPLICATE_OBJECT" if reused else None, db=db, tenant=tenant)
    _audit(db, tenant, "attachment_finalized", attachment.id, document_id=str(identity.document_id),
           reused=reused, security_status="QUARANTINED")
    db.flush()
    # Final live-time fence, including time spent on legacy-object verification.
    if _now(db) >= deadline:
        raise IntakeError("INTAKE_UPLOAD_FENCED")


def _observe_after_error(db, tenant, submission_id):
    # A new authenticated Session sees committed truth even after a lost ACK.
    with Session(db.get_bind()) as fresh:
        return intake_status(fresh, tenant=tenant, submission_id=submission_id, upload_permission=True)


def _record_failed_write(db, tenant, object_id, token, code, storage):
    # Fresh durable read also arbitrates an ambiguous finalization COMMIT.
    # A committed REFERENCED/ORPHAN result wins over the client's exception.
    with Session(db.get_bind()) as fresh:
        _authorize(fresh, tenant)
        upload = _locked(fresh, tenant, IntakeStoredObject, object_id)
        if upload is not None and upload.state == "UPLOADING" and upload.lease_token == token:
            _finish_object(upload, "ORPHAN", _now(fresh), code, db=fresh, tenant=tenant)
            _audit(fresh, tenant, "write_incomplete", upload.id, failure_code=code)
            fresh.commit()
        elif upload is not None and upload.state == "CLEANED":
            # Storage has no DB fence: a retired writer may have published
            # after the earlier absence observation. This is a cleanup request,
            # not a successful publication or a fresh upload lease/budget.
            try:
                with storage.open_document(f"{tenant.organization_id}/{object_id}"):
                    pass
            except FileNotFoundError:
                return  # Still durably watched if publication happens later.
            _finish_object(upload, "ORPHAN", _now(fresh), "LATE_WRITE", db=fresh, tenant=tenant)
            _audit(fresh, tenant, "cleanup_required", upload.id, failure_code="LATE_WRITE")
            fresh.commit()


def submit_intake(db: Session, *, storage: DocumentStorage, tenant: TenantContext,
                  idempotency_key: str, inputs: list[UploadInput], settings: Settings, channel="WEB", metadata: dict | None = None) -> dict:
    if db.new or db.dirty or db.deleted:
        raise IntakeError("INTAKE_CLEAN_SESSION_REQUIRED")
    _authorize(db, tenant)
    db.commit()  # Release the authentication read transaction before byte I/O.
    prepared = prepare_uploads(inputs, settings)
    try:
        submission_id = _reserve(db, tenant, idempotency_key, channel, prepared, metadata)
        durable = intake_status(db, tenant=tenant, submission_id=submission_id, upload_permission=True)
        if durable["status"] in ("QUARANTINED", "REVIEW_REQUIRED", "RELEASED"):
            return durable
        reconcile_intake(db, storage=storage, tenant=tenant, submission_id=submission_id)
        _authorize(db, tenant)
        attachments = db.scalars(select(IntakeAttachment).where(IntakeAttachment.submission_id == submission_id,
            IntakeAttachment.organization_id == tenant.organization_id).order_by(IntakeAttachment.ordinal)).all()
        attachment_ids = [a.id for a in attachments]
        db.commit()
        for attachment_id, p in zip(attachment_ids, prepared, strict=True):
            lease = _lease(db, tenant, attachment_id)
            if lease is None:
                continue
            object_id, token = lease
            phase = "STORAGE_FAILED"
            try:
                stored = storage.store(organization_id=tenant.organization_id, document_id=object_id, source=p.source)
                verified = storage.inspect(stored.storage_reference)
                if stored != verified:
                    raise IntakeError("INTAKE_STORAGE_INTEGRITY")
                phase = "FINALIZATION_FAILED"
                _finalize(db, storage, tenant, attachment_id, object_id, token, verified)
                db.commit()
            except Exception as error:
                db.rollback()
                # Never compensate a COMMIT error by deleting bytes. The lease
                # remains recoverable, or committed finalization is observed.
                if isinstance(error, IntakeError):
                    phase = {"INTAKE_HISTORICAL_AMBIGUITY":"HISTORICAL_REVIEW", "INTAKE_STORAGE_INTEGRITY":"STORAGE_INTEGRITY"}.get(str(error), phase)
                elif isinstance(error, DBAPIError) and getattr(error.orig, "sqlstate", None) == "P4001":
                    phase = "HISTORICAL_REVIEW"
                _record_failed_write(db, tenant, object_id, token, phase, storage)
                return _observe_after_error(db, tenant, submission_id)
        return intake_status(db, tenant=tenant, submission_id=submission_id, upload_permission=True)
    finally:
        for p in prepared:
            p.source.close()


def intake_status(db: Session, *, tenant: TenantContext, submission_id: UUID, upload_permission=False) -> dict:
    _authorize(db, tenant, P.DOCUMENT_UPLOAD if upload_permission else P.DOCUMENT_READ)
    if isinstance(tenant, ServiceIntakePrincipal):
        from types import SimpleNamespace
        data = write(db, tenant, "read_status", {"id": submission_id})
        if data is None:
            raise ResourceNotFoundError("Intake submission is unavailable.")
        submission = SimpleNamespace(**data["submission"])
        attachments = [SimpleNamespace(**a) for a in data["attachments"]]
        latest_values = {row["attachment_id"]: SimpleNamespace(**row) for row in data["latest"]}
        latest = {a.id: latest_values.get(a.id) for a in attachments}
        failures = {identity: row.failure_code if row else None for identity,row in latest.items()}
        complete = len(attachments) == submission.attachment_count and all(a.document_id for a in attachments)
        review = any(failures.get(a.id) == "HISTORICAL_REVIEW" for a in attachments if not a.document_id)
        security, scan_progress = {}, {}
        for row in data["security"]:
            document_id = row["document_id"]
            security[document_id] = 'SCANNING' if row["job_status"] == 'RUNNING' else row["status"]
            scan_progress[document_id] = {'scan_job_status': row["job_status"], 'scan_attempt_count': row["attempt_count"],
                'scan_next_attempt_at': row["run_after"] if row["job_status"] == 'RETRY' else None}
    else:
        submission = db.scalar(select(IntakeSubmission).where(IntakeSubmission.id == submission_id,
            IntakeSubmission.organization_id == tenant.organization_id))
        if submission is None:
            raise ResourceNotFoundError("Intake submission is unavailable.")
        attachments = db.scalars(select(IntakeAttachment).where(IntakeAttachment.submission_id == submission_id,
            IntakeAttachment.organization_id == tenant.organization_id).order_by(IntakeAttachment.ordinal)).all()
        # At most ten indexed lookups; do not materialize an unbounded retry history.
        latest = {a.id:db.execute(select(IntakeStoredObject.failure_code, IntakeStoredObject.state).where(
            IntakeStoredObject.attachment_id == a.id, IntakeStoredObject.organization_id == tenant.organization_id)
            .order_by(IntakeStoredObject.created_at.desc(), IntakeStoredObject.id.desc()).limit(1)).one_or_none() for a in attachments}
        failures = {identity:row.failure_code if row else None for identity,row in latest.items()}
        complete = len(attachments) == submission.attachment_count and all(a.document_id for a in attachments)
        review = any(failures.get(a.id) == "HISTORICAL_REVIEW" for a in attachments if not a.document_id)
        security, scan_progress = {}, {}
        if db.get_bind().dialect.name != 'postgresql' or db.scalar(text("SELECT to_regclass('public.document_security_state')")):
            from app.domain.document_security import DocumentSecurityState
            security = dict(db.execute(select(DocumentSecurityState.document_id,DocumentSecurityState.status).where(
                DocumentSecurityState.organization_id==tenant.organization_id,
                DocumentSecurityState.document_id.in_([a.document_id for a in attachments if a.document_id]))).all())
            from app.domain.document_security import DocumentScanRequest
            from app.domain.models import BackgroundJob
            jobs = db.execute(select(DocumentScanRequest.document_id,BackgroundJob.status,BackgroundJob.attempt_count,BackgroundJob.run_after).join(BackgroundJob,
                (BackgroundJob.id==DocumentScanRequest.job_id)&(BackgroundJob.organization_id==DocumentScanRequest.organization_id))
                .where(DocumentScanRequest.organization_id==tenant.organization_id,
                    DocumentScanRequest.document_id.in_([a.document_id for a in attachments if a.document_id]))).all()
            for document_id, job_status, attempts, due in jobs:
                value=job_status.value if hasattr(job_status,'value') else job_status
                scan_progress[document_id]={'scan_job_status':value,'scan_attempt_count':attempts,
                    'scan_next_attempt_at':due.isoformat() if value=='RETRY' else None}
                if value=='RUNNING':security[document_id]='SCANNING'
    released = complete and all(security.get(a.document_id)=='RELEASED' for a in attachments)
    return {"id": str(submission.id), "correlation_id": str(submission.correlation_id), "channel": submission.channel,
        "status": ("RELEASED" if released else "QUARANTINED") if complete else ("REVIEW_REQUIRED" if review else "INCOMPLETE"),
        "attachments": [{"id": str(a.id), "ordinal": a.ordinal, "filename": a.filename,
            "content_type": a.detected_content_type, "size_bytes": a.size_bytes,
            "document_id": str(a.document_id) if a.document_id else None,
            "storage_status": "PRESENT" if a.document_id else "INCOMPLETE", "security_status": security.get(a.document_id,"UNASSESSED"),
            **scan_progress.get(a.document_id,{}),
            "staging_status": latest[a.id].state if latest[a.id] else "RESERVED",
            "failure_code": None if a.document_id else failures.get(a.id)} for a in attachments]}


def reconcile_intake(db: Session, *, storage: DocumentStorage, tenant: TenantContext,
                     submission_id: UUID, limit: int = 10) -> dict:
    """Explicit bounded repair of staging only. No daemon or document processing.

    Lock order matches finalization: attachment -> upload. CLEANED records are
    point-in-time absence observations, not publication fences. They remain
    durably watchable even if a late writer crashes before recording failure.
    Oldest-check ordering rotates bounded scans across the entire submission.
    """
    if not 1 <= limit <= 10:
        raise IntakeError("INTAKE_RECONCILE_LIMIT")
    intake_status(db, tenant=tenant, submission_id=submission_id, upload_permission=True)
    ids = db.scalars(select(IntakeAttachment.id).where(IntakeAttachment.submission_id == submission_id,
        IntakeAttachment.organization_id == tenant.organization_id).order_by(IntakeAttachment.ordinal)).all()
    db.commit()
    _authorize(db, tenant)
    now = _now(db)
    candidates = db.execute(select(IntakeStoredObject.id, IntakeStoredObject.attachment_id).where(
        IntakeStoredObject.attachment_id.in_(ids), IntakeStoredObject.organization_id == tenant.organization_id,
        or_(IntakeStoredObject.state.in_(("ORPHAN", "CLEANED")),
            and_(IntakeStoredObject.state == "UPLOADING", IntakeStoredObject.lease_expires_at <= now)))
        .order_by(func.coalesce(IntakeStoredObject.cleanup_checked_at, IntakeStoredObject.created_at), IntakeStoredObject.id)
        .limit(limit)).all()
    db.commit()
    cleaned = checked = 0
    for object_id, attachment_id in candidates:
        _authorize(db, tenant)
        _locked(db, tenant, IntakeAttachment, attachment_id)
        upload = _locked(db, tenant, IntakeStoredObject, object_id, skip_locked=True)
        now = _now(db)
        if upload is None or upload.state == "REFERENCED":
            db.commit()
            continue
        deadline = upload.lease_expires_at
        if deadline and deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        if upload.state == "UPLOADING":
            if deadline > now:
                db.commit()
                continue
            _finish_object(upload, "ORPHAN", now, "LEASE_EXPIRED", db=db, tenant=tenant)
            db.flush()
            _audit(db, tenant, "upload_expired", upload.id)
        reference = f"{tenant.organization_id}/{upload.id}"
        if db.scalar(select(Document.id).where(Document.organization_id == tenant.organization_id,
            Document.storage_reference == reference)) is not None:
            raise IntakeError("INTAKE_REFERENCED_OBJECT")
        checked += 1
        if upload.state == "CLEANED":
            try:
                with storage.open_document(reference):
                    pass
            except FileNotFoundError:
                if isinstance(tenant, ServiceIntakePrincipal):
                    write(db, tenant, "watch_object", {"id": upload.id})
                else:
                    upload.cleanup_checked_at = now
                db.commit()  # No audit for an empty watch poll.
                continue
            _finish_object(upload, "ORPHAN", now, "LATE_WRITE", db=db, tenant=tenant)
            db.flush()
            _audit(db, tenant, "late_publication_observed", upload.id)
        # Locks exclude finalization and retired attempts cannot regain a lease.
        # A stale physical write can still occur later: CLEANED stays watchable.
        storage.delete(reference)
        _finish_object(upload, "CLEANED", now, upload.failure_code, db=db, tenant=tenant)
        _audit(db, tenant, "orphan_cleaned", upload.id)
        cleaned += 1
        db.commit()
    return {"cleaned": cleaned, "checked": checked,
        "submission": intake_status(db, tenant=tenant, submission_id=submission_id, upload_permission=True)}
