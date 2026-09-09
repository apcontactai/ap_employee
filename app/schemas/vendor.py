from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class VendorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    tax_identifier: str | None = Field(default=None, max_length=128)


class VendorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    name: str
    tax_identifier: str | None
    created_at: datetime
    updated_at: datetime

