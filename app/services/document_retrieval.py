"""Authorized, integrity-verified retrieval. No transaction spans client streaming."""
from dataclasses import dataclass
from typing import BinaryIO

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.db.session import establish_validated_tenant_context
from app.domain.document_security import DocumentSecurityAssessment,DocumentSecurityState
from app.domain.models import BackgroundJob,BackgroundJobRun,Document,DocumentLink
from app.domain.permissions import PermissionCode as P
from app.services.authorization import require_permissions
from app.services.errors import ResourceNotFoundError
from app.services.invoice import authorize_invoice_evidence_access
from app.services.intake import safe_filename
from app.storage.verification import verified_spool
from app.storage.local import DocumentIntegrityError,DocumentTooLargeError
from app.storage.s3 import StorageUnavailableError


class DocumentNotReleasedError(ValueError):
    pass


def released_document_query(document_id, organization_id):
    return (select(DocumentSecurityState.document_id)
        .join(DocumentSecurityAssessment,(DocumentSecurityAssessment.run_id==DocumentSecurityState.assessment_run_id)
              &(DocumentSecurityAssessment.organization_id==DocumentSecurityState.organization_id))
        .join(BackgroundJob,(BackgroundJob.id==DocumentSecurityState.job_id)&(BackgroundJob.organization_id==DocumentSecurityState.organization_id))
        .join(BackgroundJobRun,(BackgroundJobRun.id==DocumentSecurityAssessment.run_id)&(BackgroundJobRun.organization_id==DocumentSecurityState.organization_id))
        .join(Document,(Document.id==DocumentSecurityState.document_id)&(Document.organization_id==DocumentSecurityState.organization_id))
        .where(Document.id==document_id,Document.organization_id==organization_id,DocumentSecurityState.status=='RELEASED',
            DocumentSecurityAssessment.outcome=='CLEAN',DocumentSecurityAssessment.code=='POLICY_ACCEPTED',
            DocumentSecurityAssessment.policy_version==1,DocumentSecurityAssessment.document_id==Document.id,
            DocumentSecurityAssessment.content_sha256==Document.content_sha256,DocumentSecurityAssessment.size_bytes==Document.size_bytes,
            BackgroundJob.status=='COMPLETED',BackgroundJob.job_type=='DOCUMENT_SECURITY_SCAN',
            BackgroundJobRun.job_id==BackgroundJob.id,BackgroundJobRun.outcome=='COMPLETED',
            BackgroundJobRun.claim_service_identity_id==DocumentSecurityAssessment.service_identity_id))


def _authorize(db,tenant,document_id):
    require_permissions(db,tenant,[P.DOCUMENT_READ])
    establish_validated_tenant_context(db,tenant.organization_id)
    document=db.scalar(select(Document).where(Document.id==document_id,Document.organization_id==tenant.organization_id))
    if document is None:raise ResourceNotFoundError('Document unavailable.')
    if db.scalar(released_document_query(document_id,tenant.organization_id)) is None:
        raise DocumentNotReleasedError('DOCUMENT_NOT_RELEASED')
    links=db.scalars(select(DocumentLink.invoice_id).where(DocumentLink.document_id==document_id,
        DocumentLink.organization_id==tenant.organization_id).limit(101)).all()
    if len(links)>100:raise DocumentNotReleasedError('DOCUMENT_RESOURCE_REVIEW_REQUIRED')
    for invoice_id in links:
        authorize_invoice_evidence_access(db,organization_id=tenant.organization_id,actor_user_id=tenant.user_id,invoice_id=invoice_id)
    if document.content_type not in ('application/pdf','image/png','image/jpeg'):
        raise DocumentNotReleasedError('DOCUMENT_CONTENT_TYPE_UNAVAILABLE')
    return document


@dataclass
class RetrievedDocument:
    source: BinaryIO
    manager: object
    filename: str
    content_type: str
    size_bytes: int
    closed: bool=False

    def close(self):
        if not self.closed:
            self.closed=True
            self.manager.__exit__(None,None,None)

    def chunks(self):
        try:
            while part:=self.source.read(64*1024):yield part
        finally:self.close()


def prepare_document_retrieval(db, *, tenant, document_id, storage):
    document=_authorize(db,tenant,document_id)
    reference,size,digest,mime,name=(document.storage_reference,document.size_bytes,document.content_sha256,document.content_type,document.original_filename)
    db.commit()
    manager=verified_spool(storage,reference,expected_size=size,expected_sha256=digest)
    try:
        source=manager.__enter__()
    except (DocumentIntegrityError,DocumentTooLargeError,FileNotFoundError,StorageUnavailableError,OSError) as error:
        code='STORAGE_INTEGRITY' if isinstance(error,(DocumentIntegrityError,DocumentTooLargeError,FileNotFoundError)) else 'STORAGE_UNAVAILABLE'
        with Session(db.get_bind()) as fresh:
            _authorize(fresh,tenant,document_id)
            record_audit_event(fresh,organization_id=tenant.organization_id,actor_user_id=tenant.user_id,
                event_type='document.retrieval_failed',entity_type='document',entity_id=document_id,
                metadata={'actor_type':'HUMAN','code':code})
            fresh.commit()
        raise
    try:
        # Authorization/security truth is rechecked after I/O, before audit and
        # before the first byte is returned. Canonical objects are never repaired.
        with Session(db.get_bind()) as fresh:
            _authorize(fresh,tenant,document_id)
            record_audit_event(fresh,organization_id=tenant.organization_id,actor_user_id=tenant.user_id,
                event_type='document.retrieved',entity_type='document',entity_id=document_id,
                metadata={'actor_type':'HUMAN','security_policy_version':1})
            fresh.commit()
        return RetrievedDocument(source,manager,safe_filename(name),mime,size)
    except BaseException:
        manager.__exit__(None,None,None)
        raise
