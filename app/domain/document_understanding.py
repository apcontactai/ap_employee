"""Document-level system attempts; reuse M2 ExtractionField/EvidenceAnchor."""
from datetime import datetime
from uuid import UUID
from sqlalchemy import DateTime,ForeignKey,ForeignKeyConstraint,Integer,JSON,String,UniqueConstraint,Uuid,func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped,mapped_column
from app.db.base import Base


class DocumentUnderstandingRequest(Base):
    __tablename__='document_understanding_requests'
    job_id:Mapped[UUID]=mapped_column(Uuid,primary_key=True)
    organization_id:Mapped[UUID]=mapped_column(Uuid)
    document_id:Mapped[UUID]=mapped_column(Uuid)
    content_sha256:Mapped[str]=mapped_column(String(64))
    size_bytes:Mapped[int]=mapped_column(Integer)
    release_run_id:Mapped[UUID]=mapped_column(Uuid)
    release_job_id:Mapped[UUID]=mapped_column(Uuid)
    pipeline_version:Mapped[int]=mapped_column(Integer)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())
    __table_args__=(UniqueConstraint('document_id','organization_id','pipeline_version'),
        UniqueConstraint('job_id','organization_id','document_id','content_sha256','size_bytes','release_run_id','pipeline_version'),
        ForeignKeyConstraint(['job_id','organization_id'],['background_jobs.id','background_jobs.organization_id'],ondelete='RESTRICT'),
        ForeignKeyConstraint(['document_id','organization_id','content_sha256','size_bytes'],['document_content_identities.document_id','document_content_identities.organization_id','document_content_identities.content_sha256','document_content_identities.size_bytes'],ondelete='RESTRICT'),
        ForeignKeyConstraint(['release_run_id','organization_id','document_id','release_job_id'],['document_security_assessments.run_id','document_security_assessments.organization_id','document_security_assessments.document_id','document_security_assessments.job_id'],ondelete='RESTRICT'))


class DocumentUnderstandingAttempt(Base):
    __tablename__='document_understanding_attempts'
    run_id:Mapped[UUID]=mapped_column(Uuid,primary_key=True)
    job_id:Mapped[UUID]=mapped_column(Uuid)
    organization_id:Mapped[UUID]=mapped_column(Uuid)
    document_id:Mapped[UUID]=mapped_column(Uuid)
    content_sha256:Mapped[str]=mapped_column(String(64))
    size_bytes:Mapped[int]=mapped_column(Integer)
    release_run_id:Mapped[UUID]=mapped_column(Uuid)
    pipeline_version:Mapped[int]=mapped_column(Integer)
    service_identity_id:Mapped[UUID]=mapped_column(Uuid)
    observer_service_identity_id:Mapped[UUID]=mapped_column(Uuid)
    classification:Mapped[str]=mapped_column(String(24))
    outcome:Mapped[str]=mapped_column(String(24))
    code:Mapped[str]=mapped_column(String(40))
    provider:Mapped[str]=mapped_column(String(80))
    pages:Mapped[list]=mapped_column(JSON().with_variant(JSONB,'postgresql'))
    started_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    observed_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())
    audit_event_id:Mapped[UUID]=mapped_column(Uuid,ForeignKey('audit_events.id',ondelete='RESTRICT'),unique=True)
    __table_args__=(UniqueConstraint('run_id','organization_id'),UniqueConstraint('run_id','organization_id','document_id','job_id'),
        ForeignKeyConstraint(['job_id','organization_id','document_id','content_sha256','size_bytes','release_run_id','pipeline_version'],['document_understanding_requests.job_id','document_understanding_requests.organization_id','document_understanding_requests.document_id','document_understanding_requests.content_sha256','document_understanding_requests.size_bytes','document_understanding_requests.release_run_id','document_understanding_requests.pipeline_version'],ondelete='RESTRICT'),
        ForeignKeyConstraint(['run_id','organization_id'],['background_job_runs.id','background_job_runs.organization_id'],ondelete='RESTRICT'),
        ForeignKeyConstraint(['service_identity_id','organization_id'],['service_identities.id','service_identities.organization_id'],ondelete='RESTRICT'),
        ForeignKeyConstraint(['observer_service_identity_id','organization_id'],['service_identities.id','service_identities.organization_id'],ondelete='RESTRICT'))


class DocumentUnderstandingState(Base):
    __tablename__='document_understanding_state'
    document_id:Mapped[UUID]=mapped_column(Uuid,primary_key=True)
    organization_id:Mapped[UUID]=mapped_column(Uuid,primary_key=True)
    job_id:Mapped[UUID]=mapped_column(Uuid)
    attempt_run_id:Mapped[UUID]=mapped_column(Uuid)
    outcome:Mapped[str]=mapped_column(String(24))
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())
    __table_args__=(ForeignKeyConstraint(['attempt_run_id','organization_id','document_id','job_id'],['document_understanding_attempts.run_id','document_understanding_attempts.organization_id','document_understanding_attempts.document_id','document_understanding_attempts.job_id'],ondelete='RESTRICT'),)
