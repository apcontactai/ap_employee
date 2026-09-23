from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import (
    TenantContext,
    require_material_permissions,
    require_permissions,
)
from app.domain.permissions import PermissionCode as P
from app.db.session import get_db
from app.schemas.vendor import VendorCreate, VendorRead
from app.services.errors import ResourceNotFoundError
from app.services.vendor import create_vendor, get_vendor, list_vendors

router = APIRouter(prefix="/organizations/{organization_id}/vendors", tags=["vendors"])


@router.post("", response_model=VendorRead, status_code=status.HTTP_201_CREATED)
def create_vendor_endpoint(
    organization_id: UUID,
    payload: VendorCreate,
    tenant: Annotated[
        TenantContext,
        Depends(
            require_material_permissions(
                P.VENDOR_CREATE,
                action="vendor.create",
                attempted_entity_type="vendor",
            )
        ),
    ],
    db: Session = Depends(get_db),
) -> VendorRead:
    try:
        return create_vendor(
            db,
            organization_id=organization_id,
            actor_user_id=tenant.user_id,
            name=payload.name,
            tax_identifier=payload.tax_identifier,
        )
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A vendor with this name already exists in this organization.",
        ) from None


@router.get("", response_model=list[VendorRead])
def list_vendors_endpoint(
    organization_id: UUID,
    _: Annotated[TenantContext, Depends(require_permissions(P.VENDOR_READ))],
    db: Session = Depends(get_db),
) -> list[VendorRead]:
    return list_vendors(db, organization_id=organization_id)


@router.get("/{vendor_id}", response_model=VendorRead)
def get_vendor_endpoint(
    organization_id: UUID,
    vendor_id: UUID,
    _: Annotated[TenantContext, Depends(require_permissions(P.VENDOR_READ))],
    db: Session = Depends(get_db),
) -> VendorRead:
    try:
        return get_vendor(db, organization_id=organization_id, vendor_id=vendor_id)
    except ResourceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
