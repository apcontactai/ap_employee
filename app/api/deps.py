from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import (
    DurableAuditWriteError,
    persist_material_authorization_denial,
)
from app.db.session import establish_validated_tenant_context, get_audit_db, get_db
from app.api.identity import HumanPrincipal, get_human_principal
from app.domain.enums import MembershipStatus
from app.domain.models import OrganizationMembership
from app.services.authorization import (
    AuthorizationDeniedError,
    AuthorizationDenialReason,
    TenantContext,
    require_permissions as authorize_permissions,
)


_MATERIAL_AUDIT_UNAVAILABLE_DETAIL = (
    "Authorization audit service is temporarily unavailable."
)


def require_permissions(*permissions: str):
    def dependency(
        tenant: Annotated[TenantContext, Depends(get_tenant_context)],
        db: Session = Depends(get_db),
    ) -> TenantContext:
        try:
            authorize_permissions(db, tenant, permissions)
        except AuthorizationDeniedError as error:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Operation is not authorized.") from error
        return tenant
    return dependency


def require_material_permissions(
    *permissions: str,
    action: str,
    attempted_entity_type: str,
    attempted_entity_id_parameter: str | None = None,
):
    """Require authority and durably audit attributable material denials."""

    if not action or not attempted_entity_type:
        raise ValueError("Material authorization audit identifiers are required.")

    def dependency(
        request: Request,
        organization_id: UUID,
        x_organization_id: Annotated[UUID, Header(alias="X-Organization-ID")],
        principal: Annotated[HumanPrincipal, Depends(get_human_principal)],
        db: Session = Depends(get_db),
        audit_db: Session = Depends(get_audit_db),
    ) -> TenantContext:
        if x_organization_id != organization_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Organization context does not match the requested "
                    "organization."
                ),
            )

        membership = _get_membership(
            db,
            user_id=principal.user_id,
            organization_id=organization_id,
        )
        if membership is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User is not authorized for the requested organization.",
            )

        attempted_entity_id = _attempted_entity_id(
            request,
            attempted_entity_id_parameter,
        )
        if membership.status != MembershipStatus.ACTIVE:
            _raise_material_denial(
                request_db=db,
                audit_db=audit_db,
                organization_id=membership.organization_id,
                actor_user_id=principal.user_id,
                action=action,
                permissions=permissions,
                reason=AuthorizationDenialReason.INACTIVE_MEMBERSHIP.value,
                attempted_entity_type=attempted_entity_type,
                attempted_entity_id=attempted_entity_id,
                response_detail=(
                    "User is not authorized for the requested organization."
                ),
            )

        establish_validated_tenant_context(db, membership.organization_id)
        tenant = TenantContext(
            organization_id=membership.organization_id,
            user_id=principal.user_id,
        )
        try:
            authorize_permissions(db, tenant, permissions)
        except AuthorizationDeniedError as error:
            _raise_material_denial(
                request_db=db,
                audit_db=audit_db,
                organization_id=membership.organization_id,
                actor_user_id=principal.user_id,
                action=action,
                permissions=permissions,
                reason=error.reason.value,
                attempted_entity_type=attempted_entity_type,
                attempted_entity_id=attempted_entity_id,
                response_detail="Operation is not authorized.",
            )
        return tenant

    return dependency


def _get_membership(
    db: Session,
    *,
    user_id: UUID,
    organization_id: UUID,
) -> OrganizationMembership | None:
    return db.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.organization_id == organization_id,
        )
    )


def _attempted_entity_id(
    request: Request,
    parameter_name: str | None,
) -> UUID | None:
    if parameter_name is None:
        return None
    raw_value = request.path_params.get(parameter_name)
    try:
        return UUID(str(raw_value))
    except (TypeError, ValueError, AttributeError):
        return None


def _raise_material_denial(
    *,
    request_db: Session,
    audit_db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    action: str,
    permissions: tuple[str, ...],
    reason: str,
    attempted_entity_type: str,
    attempted_entity_id: UUID | None,
    response_detail: str,
    existing_resource_verified: bool = False,
) -> None:
    try:
        persist_material_authorization_denial(
            request_db=request_db,
            audit_db=audit_db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action=action,
            required_permissions=permissions,
            reason=reason,
            attempted_entity_type=attempted_entity_type,
            attempted_entity_id=attempted_entity_id,
            existing_resource_verified=existing_resource_verified,
        )
    except DurableAuditWriteError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_MATERIAL_AUDIT_UNAVAILABLE_DETAIL,
        ) from error
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=response_detail,
    )


def raise_material_authorization_denial(
    *,
    request_db: Session,
    audit_db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    action: str,
    permissions: tuple[str, ...],
    reason: str,
    attempted_entity_type: str,
    attempted_entity_id: UUID,
    existing_resource_verified: bool,
) -> None:
    """Persist a resource-aware material denial and raise the safe HTTP error."""

    _raise_material_denial(
        request_db=request_db,
        audit_db=audit_db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action=action,
        permissions=permissions,
        reason=reason,
        attempted_entity_type=attempted_entity_type,
        attempted_entity_id=attempted_entity_id,
        response_detail="Operation is not authorized.",
        existing_resource_verified=existing_resource_verified,
    )


def get_tenant_context(
    organization_id: UUID,
    x_organization_id: Annotated[UUID, Header(alias="X-Organization-ID")],
    principal: Annotated[HumanPrincipal, Depends(get_human_principal)],
    db: Session = Depends(get_db),
) -> TenantContext:
    """Resolve active membership; this context grants no financial authority."""

    if x_organization_id != organization_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context does not match the requested organization.",
        )

    membership = _get_membership(
        db,
        user_id=principal.user_id,
        organization_id=organization_id,
    )
    if membership is None or membership.status != MembershipStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not authorized for the requested organization.",
        )
    establish_validated_tenant_context(db, membership.organization_id)
    return TenantContext(organization_id=organization_id, user_id=principal.user_id)
