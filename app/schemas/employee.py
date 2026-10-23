from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CapabilityRevisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    decision: Literal["ASSIGNED", "REVOKED"]


class CapabilityRevisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    employee_id: UUID
    revision_number: int
    profile_key: str
    profile_version: int
    decision: Literal["ASSIGNED", "REVOKED"]
    changed_by_membership_id: UUID
    created_at: datetime


class EmployeeStepEnqueueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expected_invoice_version_id: UUID
    expected_row_version: int = Field(ge=1, strict=True)


class EmployeeStepRead(BaseModel):
    plan_id: UUID
    plan_revision_number: int
    task_id: UUID
    task_status: str
    action_id: UUID
    action_type: str
    action_version: int
    action_status: str
    job_id: UUID
    job_status: str
    reused: bool
