"""Authorized candidate read model. Current release and linked entity scopes apply."""
from sqlalchemy import select
from app.domain.document_understanding import DocumentUnderstandingAttempt as Attempt,DocumentUnderstandingRequest as Request,DocumentUnderstandingState as State
from app.domain.models import BackgroundJob,ExtractionField,EvidenceAnchor
from app.services.document_retrieval import _authorize


def read_understanding(db,*,tenant,document_id,attempt_id=None):
    # Same human permission, tenant, release and linked Invoice/entity controls
    # as document retrieval. No contents, keys, confidence or raw provider dump.
    _authorize(db,tenant,document_id)
    request=db.scalar(select(Request).where(Request.document_id==document_id,Request.organization_id==tenant.organization_id,Request.pipeline_version==1))
    base=dict(document_id=str(document_id),pipeline_version=1,classification=None,processing_state='NOT_SCHEDULED',
        problem=None,headers=[],lines=[],pages=[],candidate_only=True)
    if request is None:return base
    job=db.scalar(select(BackgroundJob).where(BackgroundJob.id==request.job_id,BackgroundJob.organization_id==tenant.organization_id))
    state=db.scalar(select(State).where(State.document_id==document_id,State.organization_id==tenant.organization_id))
    base['processing_state']=job.status.value
    base.update(job_status=job.status.value,attempt_count=job.attempt_count,
        next_attempt_at=job.run_after.isoformat() if job.status.value in ('PENDING','RETRY') else None)
    if state is None:return base
    attempt=db.scalar(select(Attempt).where(Attempt.run_id==state.attempt_run_id,Attempt.organization_id==tenant.organization_id))
    if attempt_id is not None:
        attempt=db.scalar(select(Attempt).where(Attempt.run_id==attempt_id,Attempt.organization_id==tenant.organization_id,Attempt.document_id==document_id))
        if attempt is None:raise ValueError('UNDERSTANDING_ATTEMPT_UNAVAILABLE')
    base.update(classification=attempt.classification,problem=attempt.code,
        processing_state=job.status.value if job.status.value in ('RETRY','DEAD_LETTER') else attempt.outcome,
        last_attempt_outcome=attempt.outcome,
        attempt_id=str(attempt.run_id),pages=attempt.pages)
    fields=db.scalars(select(ExtractionField).where(ExtractionField.understanding_run_id==attempt.run_id,
        ExtractionField.organization_id==tenant.organization_id).order_by(ExtractionField.line_position.nulls_first(),ExtractionField.field_name).limit(2428)).all()
    if len(fields)>2427:raise ValueError('UNDERSTANDING_RESOURCE_LIMIT')
    ids=[f.id for f in fields]
    anchors=db.scalars(select(EvidenceAnchor).where(EvidenceAnchor.extraction_field_id.in_(ids),
        EvidenceAnchor.organization_id==tenant.organization_id).order_by(EvidenceAnchor.anchor_position).limit(9709)).all() if ids else []
    if len(anchors)>9708:raise ValueError('UNDERSTANDING_RESOURCE_LIMIT')
    evidence={}
    for e in anchors:evidence.setdefault(e.extraction_field_id,[]).append(dict(id=str(e.id),page=e.page_number,
        text=e.source_text,location=e.location_json))
    rows={}
    for f in fields:
        value=dict(id=str(f.id),name=f.field_name,status=f.candidate_status,raw=f.raw_value_json,value=f.normalized_value_json,evidence=evidence.get(f.id,[]))
        if f.line_position is None:base['headers'].append(value)
        else:rows.setdefault(f.line_position,[]).append(value)
    base['lines']=[dict(position=n,fields=values) for n,values in sorted(rows.items())]
    return base
