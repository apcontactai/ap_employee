from uuid import UUID

from pydantic import BaseModel

from app.domain.enums import MembershipStatus


class SelfOrganizationMembership(BaseModel):
    membership_id: UUID
    organization_id: UUID
    organization_name: str
    status: MembershipStatus
    permissions: list[str]


class SelfContext(BaseModel):
    user_id: UUID
    display_name: str | None
    memberships: list[SelfOrganizationMembership]
