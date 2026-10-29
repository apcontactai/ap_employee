"""Human document-read visibility; never returns source bytes or storage/provider keys."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, require_permissions
from app.db.session import get_db
from app.domain.permissions import PermissionCode as P
from app.domain.email_intake import EmailIntakeRoute, InboundMessage, InboundMessagePart
from app.domain.intake import IntakeSubmission
from app.domain.models import BackgroundJob

router = APIRouter(prefix="/organizations/{organization_id}", tags=["inbound email"])
Reader = Annotated[TenantContext, Depends(require_permissions(P.DOCUMENT_READ))]


def receipt(db, message):
    submission = db.scalar(
        select(IntakeSubmission.id).where(
            IntakeSubmission.organization_id == message.organization_id,
            IntakeSubmission.inbound_message_id == message.id,
        )
    )
    job = db.execute(
        select(
            BackgroundJob.status, BackgroundJob.attempt_count, BackgroundJob.run_after
        ).where(
            BackgroundJob.id == message.current_job_id,
            BackgroundJob.organization_id == message.organization_id,
        )
    ).one_or_none()
    return {
        "id": str(message.id),
        "channel": "EMAIL",
        "received_at": message.received_at.isoformat(),
        "subject": (message.context or {}).get("subject", ""),
        "outcome_code": message.outcome_code,
        "recovery_generation": message.recovery_generation,
        "correlation_id": str(message.correlation_id),
        "submission_id": str(submission) if submission else None,
        "job_status": job.status if job else None,
        "attempt_count": job.attempt_count if job else 0,
        "next_attempt_at": (
            job.run_after.isoformat() if job and job.status == "RETRY" else None
        ),
    }


@router.get("/email-intake-route")
def route(
    organization_id: UUID,
    tenant: Reader,
    response: Response,
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    rows = db.execute(
        select(
            EmailIntakeRoute.inbound_address,
            EmailIntakeRoute.status,
            EmailIntakeRoute.reconciliation_required,
        )
        .where(
            EmailIntakeRoute.organization_id == tenant.organization_id,
            EmailIntakeRoute.status.in_(("ACTIVE", "DRAINING")),
        )
        .order_by(EmailIntakeRoute.id)
        .limit(10)
    ).all()
    return {
        "routes": [
            {
                "address": r.inbound_address,
                "status": r.status,
                "reconciliation_required": r.reconciliation_required,
            }
            for r in rows
        ]
    }


@router.get("/inbound-messages")
def recent(
    organization_id: UUID,
    tenant: Reader,
    response: Response,
    limit: int = Query(25, ge=1, le=25),
    before: UUID | None = None,
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    query = select(InboundMessage).where(
        InboundMessage.organization_id == tenant.organization_id
    )
    if before is not None:
        marker = db.scalar(
            select(InboundMessage).where(
                InboundMessage.id == before,
                InboundMessage.organization_id == tenant.organization_id,
            )
        )
        if marker is None:
            raise HTTPException(404, "INBOUND_MESSAGE_UNAVAILABLE")
        from sqlalchemy import tuple_

        query = query.where(
            tuple_(InboundMessage.received_at, InboundMessage.id)
            < tuple_(marker.received_at, marker.id)
        )
    values = db.scalars(
        query.order_by(
            InboundMessage.received_at.desc(), InboundMessage.id.desc()
        ).limit(limit + 1)
    ).all()
    return {
        "messages": [receipt(db, m) for m in values[:limit]],
        "next_before": str(values[limit - 1].id) if len(values) > limit else None,
    }


@router.get("/inbound-messages/{message_id}")
def detail(
    organization_id: UUID,
    message_id: UUID,
    tenant: Reader,
    response: Response,
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    message = db.scalar(
        select(InboundMessage).where(
            InboundMessage.id == message_id,
            InboundMessage.organization_id == tenant.organization_id,
        )
    )
    if message is None:
        raise HTTPException(404, "INBOUND_MESSAGE_UNAVAILABLE")
    parts = db.scalars(
        select(InboundMessagePart)
        .where(
            InboundMessagePart.inbound_message_id == message.id,
            InboundMessagePart.organization_id == tenant.organization_id,
        )
        .order_by(InboundMessagePart.part_order)
        .limit(100)
    ).all()
    return {
        **receipt(db, message),
        "context": message.context,
        "parts": [
            {
                "id": str(p.id),
                "part_path": p.part_path,
                "part_order": p.part_order,
                "filename": p.filename,
                "content_type": p.claimed_content_type,
                "size_bytes": p.size_bytes,
                "disposition": p.disposition,
                "candidate_ordinal": p.candidate_ordinal,
                "intake_attachment_id": (
                    str(p.intake_attachment_id) if p.intake_attachment_id else None
                ),
            }
            for p in parts
        ],
    }
