"""Bounded human-authenticated intake. Machine credentials are a later slice."""
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, require_permissions
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.domain.permissions import PermissionCode as P
from app.services.authorization import AuthorizationDeniedError
from app.services.errors import ResourceNotFoundError
from app.services.intake import IntakeConflict, IntakeError, UploadInput, intake_status, submit_intake
from app.storage.base import DocumentStorage
from app.storage.dependencies import get_document_storage

router = APIRouter(prefix="/organizations/{organization_id}/intake-submissions", tags=["intake"])


@router.post("", status_code=202)
def upload_submission(
    organization_id: UUID,
    files: Annotated[list[UploadFile], File()],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
    tenant: Annotated[TenantContext, Depends(require_permissions(P.DOCUMENT_UPLOAD))],
    channel: Literal["WEB", "API"] = "WEB",
    db: Session = Depends(get_db),
    storage: DocumentStorage = Depends(get_document_storage),
    settings: Settings = Depends(get_settings),
):
    try:
        return submit_intake(db, storage=storage, tenant=tenant, idempotency_key=idempotency_key,
            inputs=[UploadInput(f.filename or "document", f.content_type, f.file) for f in files],
            settings=settings, channel=channel)
    except IntakeConflict as error:
        db.rollback()
        raise HTTPException(409, str(error)) from None
    except IntakeError as error:
        db.rollback()
        code = str(error)
        status = 503 if code == "INTAKE_VALIDATION_UNAVAILABLE" else 413 if code in ("INTAKE_SIZE_LIMIT", "INTAKE_FILE_COUNT") else 400
        raise HTTPException(status, code) from None
    except AuthorizationDeniedError:
        db.rollback()
        raise HTTPException(403, "Operation is not authorized.") from None
    except Exception:
        db.rollback()
        raise HTTPException(503, "INTAKE_TEMPORARILY_UNAVAILABLE") from None
    finally:
        for file in files:
            file.file.close()


@router.get("/{submission_id}")
def submission_status(organization_id: UUID, submission_id: UUID,
    tenant: Annotated[TenantContext, Depends(require_permissions(P.DOCUMENT_READ))],
    db: Session = Depends(get_db)):
    try:
        return intake_status(db, tenant=tenant, submission_id=submission_id)
    except ResourceNotFoundError:
        raise HTTPException(404, "Intake submission is unavailable.") from None


class IntakeBodyLimit:
    """Count bytes while multipart is received, before it can spool unboundedly."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        intake_path = path.endswith("/intake-submissions") or ("/invoices/" in path and path.endswith("/documents"))
        review_path = "/documents/" in path and (path.endswith("/review") or "/review/" in path)
        if scope["type"] != "http" or scope.get("method") not in {"POST", "PUT"} or not (intake_path or review_path):
            return await self.app(scope, receive, send)
        # Hard ceiling independent of caller headers; service enforces any
        # smaller configured byte limit on actual file contents.
        total = 0

        async def bounded_receive():
            nonlocal total
            message = await receive()
            total += len(message.get("body", b""))
            if total > (1152 * 1024 if review_path else 51 * 1024 * 1024):
                raise HTTPException(413, "REVIEW_TOO_LARGE" if review_path else "INTAKE_SIZE_LIMIT")
            return message

        return await self.app(scope, bounded_receive, send)
