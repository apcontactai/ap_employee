"""Thin caller-committed scan adapter. SQL owns purpose/fence/policy/projection."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text


class ScanClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    organization_id: UUID
    service_identity_id: UUID
    job_id: UUID
    run_id: UUID
    attempt_number: int = Field(ge=1, le=3)
    lease_owner: str
    lease_expires_at: datetime
    document_id: UUID
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(ge=1, le=20 * 1024 * 1024)
    storage_reference: str = Field(min_length=1, max_length=512)
    policy_version: Literal[1]


def scan_context(db):
    return db.scalar(text("SELECT ap_execution.scan_context()"))


def claim_scan(db):
    raw = db.scalar(text("SELECT ap_execution.scan_claim()"))
    return None if raw is None else ScanClaim.model_validate(raw)


def finish_scan(db, *, claim: ScanClaim, result, verified_hash: str, verified_size: int):
    return db.scalar(text("SELECT ap_execution.scan_finish(:job,:run,:attempt,:hash,:size,:outcome,:code,:engine,:definitions,:definition_time)"),
        {"job":claim.job_id,"run":claim.run_id,"attempt":claim.attempt_number,"hash":verified_hash,"size":verified_size,
         "outcome":result.outcome.value,"code":result.code,"engine":result.engine_version,"definitions":result.definition_version,
         "definition_time":result.definition_time})


def reconcile_scan(db, *, claim: ScanClaim):
    return db.scalar(text("SELECT ap_execution.scan_reconcile(:job,:run)"),{"job":claim.job_id,"run":claim.run_id})


def recover_scan(db):
    return db.scalar(text("SELECT ap_execution.scan_recover()"))


class ScanRecorded(BaseModel):
    model_config = ConfigDict(extra="forbid",frozen=True)
    result_kind: Literal['RECORDED']
    run_id: UUID
    outcome: Literal['CLEAN','PROHIBITED','INCONCLUSIVE','TECHNICAL_ERROR','LEASE_EXPIRED']


class ScanUnfinished(BaseModel):
    model_config = ConfigDict(extra="forbid",frozen=True)
    result_kind: Literal['LIVE_CLAIM','EXPIRED_CLAIM','NOT_COMMITTED']
    run_id: UUID
