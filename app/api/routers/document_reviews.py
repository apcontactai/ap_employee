"""Human-only document review and authoritative promotion; bounded safe errors."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from sqlalchemy.orm import Session
from starlette.datastructures import MutableHeaders

from app.api.deps import TenantContext, raise_material_authorization_denial, require_material_permissions, require_permissions
from app.audit.service import record_audit_event
from app.db.session import get_audit_db, get_db
from app.domain.permissions import PermissionCode as P
from app.schemas.document_review import InitializeReview, PromoteReview, ReopenReview, SaveReview
from app.services import document_review as service
from app.services.authorization import AuthorizationDeniedError
from app.services.document_retrieval import DocumentNotReleasedError
from app.services.errors import ResourceNotFoundError
from app.api.routers.invoices import _parse_required_if_match

router = APIRouter(prefix="/organizations/{organization_id}", tags=["document review"])
Reader = Annotated[TenantContext, Depends(require_permissions(P.DOCUMENT_READ, P.INVOICE_REVIEW))]
Editor = Annotated[TenantContext, Depends(require_material_permissions(P.DOCUMENT_READ, P.INVOICE_CORRECT,
    action="document.review", attempted_entity_type="document", attempted_entity_id_parameter="document_id"))]
Promoter = Annotated[TenantContext, Depends(require_material_permissions(P.DOCUMENT_READ, P.INVOICE_CORRECT,
    action="document.promote", attempted_entity_type="document", attempted_entity_id_parameter="document_id"))]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


class ReviewResponsePrivacy:
    """Apply review privacy headers to dependency/validation errors as well."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        protected = (path.endswith("/document-reviews")
            or ("/documents/" in path and (path.endswith("/review") or "/review/" in path))
            or ("/invoices/" in path and "/versions/" in path))
        if scope["type"] != "http" or not protected:
            return await self.app(scope, receive, send)

        async def private_send(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update({"Cache-Control": "private, no-store",
                    "Pragma": "no-cache", "X-Content-Type-Options": "nosniff"})
            await send(message)

        return await self.app(scope, receive, private_send)


def _headers(response, result):
    response.headers.update({"Cache-Control": "private, no-store", "Pragma": "no-cache", "X-Content-Type-Options": "nosniff"})
    if isinstance(result, dict) and result.get("row_version"):
        response.headers["ETag"] = f'"{result["row_version"]}"'
    return result


def _call(db, tenant, document_id, response, operation, *, audit_db=None, action="document.review"):
    try:
        return _headers(response, operation())
    except AuthorizationDeniedError as error:
        db.rollback()
        if audit_db is not None:
            raise_material_authorization_denial(request_db=db, audit_db=audit_db,
                organization_id=tenant.organization_id, actor_user_id=tenant.user_id,
                action=getattr(error, "action", action), permissions=getattr(error, "permissions", (P.DOCUMENT_READ, P.INVOICE_CORRECT)),
                reason=error.reason.value, attempted_entity_type="document", attempted_entity_id=document_id,
                existing_resource_verified=False)
        raise HTTPException(403, "Operation is not authorized.") from None
    except ResourceNotFoundError:
        db.rollback()
        raise HTTPException(404, "Document review unavailable.") from None
    except DocumentNotReleasedError:
        db.rollback()
        raise HTTPException(409, "DOCUMENT_NOT_RELEASED") from None
    except service.ReviewError as error:
        db.rollback()
        if audit_db is not None and error.status in (409, 412):
            try:
                record_audit_event(audit_db, organization_id=tenant.organization_id, actor_user_id=tenant.user_id,
                    event_type="document.review_rejected", entity_type="document", entity_id=document_id,
                    metadata={"actor_type": "HUMAN", "code": error.code, "action": action, "reference_source": "request_path"})
                audit_db.commit()
            except Exception:
                audit_db.rollback()
                raise HTTPException(503, "REVIEW_AUDIT_UNAVAILABLE") from None
        raise HTTPException(error.status, error.code) from None
    except Exception:
        db.rollback()
        raise HTTPException(503, "DOCUMENT_REVIEW_UNAVAILABLE") from None


@router.get("/document-reviews")
def queue(organization_id: UUID, response: Response, tenant: Reader,
          limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    return _call(db, tenant, None, response, lambda: service.review_queue(db, tenant=tenant, limit=limit, offset=offset))


@router.get("/documents/{document_id}/review")
def read(organization_id: UUID, document_id: UUID, response: Response, tenant: Reader, db: Session = Depends(get_db)):
    return _call(db, tenant, document_id, response, lambda: service.read_review(db, tenant=tenant, document_id=document_id))


@router.post("/documents/{document_id}/review")
def initialize(organization_id: UUID, document_id: UUID, payload: InitializeReview, response: Response,
               tenant: Editor, idempotency_key: Key, db: Session = Depends(get_db), audit_db: Session = Depends(get_audit_db)):
    return _call(db, tenant, document_id, response, lambda: service.initialize_review(db, tenant=tenant,
        document_id=document_id, payload=payload, key=idempotency_key), audit_db=audit_db)


@router.put("/documents/{document_id}/review")
def save(organization_id: UUID, document_id: UUID, payload: SaveReview, response: Response, tenant: Editor,
         idempotency_key: Key, if_match: Annotated[list[str] | None, Header(alias="If-Match")] = None,
         db: Session = Depends(get_db), audit_db: Session = Depends(get_audit_db)):
    expected = _parse_required_if_match(if_match)
    return _call(db, tenant, document_id, response, lambda: service.save_review(db, tenant=tenant,
        document_id=document_id, payload=payload, expected=expected, key=idempotency_key), audit_db=audit_db)


@router.get("/documents/{document_id}/review/revisions")
def history(organization_id: UUID, document_id: UUID, response: Response, tenant: Reader,
            limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    return _call(db, tenant, document_id, response, lambda: service.review_history(db, tenant=tenant,
        document_id=document_id, limit=limit, offset=offset))


@router.get("/documents/{document_id}/review/revisions/{revision_id}")
def revision(organization_id: UUID, document_id: UUID, revision_id: UUID, response: Response,
             tenant: Reader, db: Session = Depends(get_db)):
    return _call(db, tenant, document_id, response, lambda: service.review_history(db, tenant=tenant,
        document_id=document_id, revision_id=revision_id))


@router.post("/documents/{document_id}/review/reopen")
def reopen(organization_id: UUID, document_id: UUID, payload: ReopenReview, response: Response, tenant: Editor,
           idempotency_key: Key, if_match: Annotated[list[str] | None, Header(alias="If-Match")] = None,
           db: Session = Depends(get_db), audit_db: Session = Depends(get_audit_db)):
    expected = _parse_required_if_match(if_match)
    return _call(db, tenant, document_id, response, lambda: service.reopen_review(db, tenant=tenant,
        document_id=document_id, payload=payload, expected=expected, key=idempotency_key), audit_db=audit_db)


@router.post("/documents/{document_id}/review/promote")
def promote(organization_id: UUID, document_id: UUID, payload: PromoteReview, response: Response, tenant: Promoter,
            idempotency_key: Key, if_match: Annotated[list[str] | None, Header(alias="If-Match")] = None,
            db: Session = Depends(get_db), audit_db: Session = Depends(get_audit_db)):
    expected = _parse_required_if_match(if_match)
    return _call(db, tenant, document_id, response, lambda: service.promote_review(db, tenant=tenant,
        document_id=document_id, payload=payload, expected=expected, key=idempotency_key), audit_db=audit_db, action="document.promote")


@router.get("/invoices/{invoice_id}/versions/{version_id}")
def invoice_version(organization_id: UUID, invoice_id: UUID, version_id: UUID, response: Response,
                    tenant: Annotated[TenantContext, Depends(require_permissions(P.INVOICE_READ))], db: Session = Depends(get_db)):
    return _call(db, tenant, None, response, lambda: service.read_invoice_version(db, tenant=tenant,
        invoice_id=invoice_id, version_id=version_id))
