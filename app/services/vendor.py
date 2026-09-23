from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import allowed_human_authorization_metadata, record_audit_event
from app.domain.models import Vendor
from app.domain.permissions import PermissionCode as P
from app.services.errors import ResourceNotFoundError


def create_vendor(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    name: str,
    tax_identifier: str | None,
) -> Vendor:
    vendor = Vendor(
        organization_id=organization_id,
        name=name.strip(),
        tax_identifier=tax_identifier.strip() if tax_identifier else None,
    )
    db.add(vendor)
    db.flush()
    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type="vendor.created",
        entity_type="vendor",
        entity_id=vendor.id,
        metadata=allowed_human_authorization_metadata(P.VENDOR_CREATE),
    )
    db.commit()
    db.refresh(vendor)
    return vendor


def list_vendors(db: Session, *, organization_id: UUID) -> list[Vendor]:
    return list(
        db.scalars(
            select(Vendor)
            .where(Vendor.organization_id == organization_id)
            .order_by(Vendor.name, Vendor.id)
        )
    )


def get_vendor(db: Session, *, organization_id: UUID, vendor_id: UUID) -> Vendor:
    vendor = db.scalar(
        select(Vendor).where(
            Vendor.id == vendor_id,
            Vendor.organization_id == organization_id,
        )
    )
    if vendor is None:
        raise ResourceNotFoundError("Vendor not found in this organization.")
    return vendor
