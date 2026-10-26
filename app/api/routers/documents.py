"""Ordinary byte retrieval is available only for protected released evidence."""
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter,Depends,HTTPException,Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import TenantContext,require_permissions
from app.db.session import get_db
from app.domain.permissions import PermissionCode as P
from app.services.authorization import AuthorizationDeniedError
from app.services.document_retrieval import DocumentNotReleasedError,prepare_document_retrieval
from app.services.errors import ResourceNotFoundError
from app.storage.base import DocumentStorage
from app.storage.dependencies import get_document_storage

router=APIRouter(prefix='/organizations/{organization_id}/documents',tags=['documents'])


@router.get('/{document_id}/understanding')
def document_understanding(organization_id:UUID,document_id:UUID,response:Response,
    tenant:Annotated[TenantContext,Depends(require_permissions(P.DOCUMENT_READ))],db:Session=Depends(get_db)):
    from app.services.document_understanding_read import read_understanding
    response.headers.update({'Cache-Control':'private, no-store','Pragma':'no-cache','X-Content-Type-Options':'nosniff'})
    try:return read_understanding(db,tenant=tenant,document_id=document_id)
    except ResourceNotFoundError:
        db.rollback();raise HTTPException(404,'Document unavailable.') from None
    except DocumentNotReleasedError:
        db.rollback();raise HTTPException(409,'DOCUMENT_NOT_RELEASED') from None
    except AuthorizationDeniedError:
        db.rollback();raise HTTPException(403,'Operation is not authorized.') from None
    except Exception:
        db.rollback();raise HTTPException(503,'DOCUMENT_UNDERSTANDING_UNAVAILABLE') from None


class DocumentResponse(StreamingResponse):
    def __init__(self,document):
        self.document=document
        extension={'application/pdf':'pdf','image/png':'png','image/jpeg':'jpg'}[document.content_type]
        super().__init__(document.chunks(),media_type=document.content_type,headers={
            'Content-Length':str(document.size_bytes),
            'Content-Disposition':f"attachment; filename=\"document.{extension}\"; filename*=UTF-8''{quote(document.filename,safe='')}",
            'X-Content-Type-Options':'nosniff','Cache-Control':'private, no-store','Pragma':'no-cache',
            'Content-Security-Policy':"default-src 'none'; sandbox"})

    async def __call__(self,*args,**kwargs):
        try:await super().__call__(*args,**kwargs)
        finally:self.document.close()  # Includes disconnect/failed-send paths.


@router.get('/{document_id}/content')
def retrieve_document(organization_id:UUID,document_id:UUID,
    tenant:Annotated[TenantContext,Depends(require_permissions(P.DOCUMENT_READ))],
    db:Session=Depends(get_db),storage:DocumentStorage=Depends(get_document_storage)):
    try:return DocumentResponse(prepare_document_retrieval(db,tenant=tenant,document_id=document_id,storage=storage))
    except ResourceNotFoundError:
        db.rollback();raise HTTPException(404,'Document unavailable.') from None
    except DocumentNotReleasedError as error:
        db.rollback();raise HTTPException(409,str(error)) from None
    except AuthorizationDeniedError:
        db.rollback();raise HTTPException(403,'Operation is not authorized.') from None
    except Exception:
        db.rollback();raise HTTPException(503,'DOCUMENT_CONTENT_UNAVAILABLE') from None
