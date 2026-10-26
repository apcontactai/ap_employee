"""Caller-committed protected adapters. All source/tenant/fence truth is in SQL."""
from typing import Literal
from datetime import datetime
from pydantic import Field
from sqlalchemy import text
from app.services.document_security import ScanUnfinished
Unfinished=ScanUnfinished
from app.understanding.contract import Strict,Understanding
from uuid import UUID


class UnderstandingClaim(Strict):
    organization_id:UUID
    service_identity_id:UUID
    job_id:UUID
    run_id:UUID
    attempt_number:int=Field(ge=1,le=3)
    lease_owner:str=Field(min_length=1,max_length=80)
    lease_expires_at:datetime
    document_id:UUID
    content_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    size_bytes:int=Field(ge=1,le=20*1024*1024)
    storage_reference:str=Field(min_length=1,max_length=512)
    pipeline_version: Literal[1]
    release_run_id: UUID
    content_type: Literal['application/pdf','image/png','image/jpeg']


class Recorded(Strict):
    result_kind:Literal['RECORDED']
    run_id:UUID
    outcome:Literal['CANDIDATES','NEEDS_REVIEW','UNREADABLE','TECHNICAL_ERROR','LEASE_EXPIRED','BLOCKED']


def understanding_context(db):return db.scalar(text('SELECT ap_execution.understanding_context()'))
def claim_understanding(db):
    raw=db.scalar(text('SELECT ap_execution.understanding_claim()'))
    return None if raw is None else UnderstandingClaim.model_validate(raw)
def finish_understanding(db,*,claim,result,verified_hash=None,verified_size=None):
    value=Understanding.model_validate(result)
    raw=db.scalar(text('SELECT ap_execution.understanding_finish(:job,:run,:attempt,:hash,:size,CAST(:result AS jsonb))'),
        dict(job=claim.job_id,run=claim.run_id,attempt=claim.attempt_number,hash=verified_hash or claim.content_sha256,
            size=verified_size if verified_size is not None else claim.size_bytes,result=value.model_dump_json()))
    return Recorded.model_validate(raw).model_dump(mode='json')
def reconcile_understanding(db,*,claim):
    raw=db.scalar(text('SELECT ap_execution.understanding_reconcile(:job,:run)'),dict(job=claim.job_id,run=claim.run_id))
    return (Recorded if raw.get('result_kind')=='RECORDED' else ScanUnfinished).model_validate(raw).model_dump(mode='json')
def recover_understanding(db):return db.scalar(text('SELECT ap_execution.understanding_recover()'))
