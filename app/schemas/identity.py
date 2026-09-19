from uuid import UUID

from pydantic import BaseModel

from app.domain.enums import LegalEntityStatus, MembershipStatus


class SelfLegalEntity(BaseModel):
    legal_entity_id: UUID
    name: str
    status: LegalEntityStatus


class SelfOrganizationMembership(BaseModel):
    membership_id: UUID
    organization_id: UUID
    organization_name: str
    status: MembershipStatus
    permissions: list[str]
    legal_entities: list[SelfLegalEntity]


class SelfContext(BaseModel):
    user_id: UUID
    display_name: str | None
    memberships: list[SelfOrganizationMembership]
