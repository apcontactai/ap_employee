"""Human operational intake reads; existing commands own all mutations."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from starlette.datastructures import MutableHeaders

from app.api.deps import TenantContext, require_permissions
from app.db.session import get_db
from app.domain.permissions import PermissionCode as P
from app.services.authorization import AuthorizationDeniedError
from app.services.errors import ResourceNotFoundError
from app.services.intake_workflow import list_workflow, read_workflow

router = APIRouter(prefix="/organizations/{organization_id}/intake-workflow", tags=["intake workflow"])
Reader = Annotated[TenantContext, Depends(require_permissions(P.DOCUMENT_READ, P.INVOICE_REVIEW))]


class IntakeWorkflowPrivacy:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        protected = "/intake-workflow" in path or "/intake-submissions" in path
        if scope["type"] != "http" or not protected:
            return await self.app(scope, receive, send)

        async def private_send(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update({"Cache-Control": "private, no-store",
                    "Pragma": "no-cache", "X-Content-Type-Options": "nosniff"})
            await send(message)
        return await self.app(scope, receive, private_send)


def _read(db, operation):
    try:
        return operation()
    except AuthorizationDeniedError:
        db.rollback()
        raise HTTPException(403, "Operation is not authorized.") from None
    except ResourceNotFoundError:
        db.rollback()
        raise HTTPException(404, "Intake workflow unavailable.") from None
    except Exception:
        db.rollback()
        raise HTTPException(503, "INTAKE_WORKFLOW_UNAVAILABLE") from None


@router.get("")
def recent(organization_id: UUID, tenant: Reader, limit: int = Query(20, ge=1, le=25),
           offset: int = Query(0, ge=0, le=1000000), attention_only: bool = False,
           db: Session = Depends(get_db)):
    return _read(db, lambda: list_workflow(db, tenant=tenant, limit=limit, offset=offset, attention_only=attention_only))


@router.get("/{submission_id}")
def receipt(organization_id: UUID, submission_id: UUID, tenant: Reader, db: Session = Depends(get_db)):
    return _read(db, lambda: read_workflow(db, tenant=tenant, submission_id=submission_id))
