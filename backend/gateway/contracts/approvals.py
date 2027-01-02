from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    Field,
    model_validator,
)

from .catalog import ObjectRef
from .common import (
    Identifier,
    Input,
    OAReason,
    PgName,
    Reason,
    RegexObjectPattern,
    SubjectType,
    UpdatedRecord,
)
from .identity import FeishuContext


class ApprovalCreate(Input):
    subject_type: SubjectType
    app_id: Identifier
    subject_id: Identifier
    objects: Annotated[list[ObjectRef], Field(min_length=1, max_length=50)]
    reason: Reason


class DecisionCreate(Input):
    decision: Literal["approved", "rejected"]
    reason: Reason


ApprovalView = Literal["pending", "synced", "rejected", "sync_error"]
OAStatus = Literal["queued", "pending", "approved", "rejected", "canceled", "deleted", "blocked"]


class ApprovalSummary(UpdatedRecord):
    id: str
    subject_type: SubjectType
    app_id: str
    subject_id: str
    subject_name: str | None = None
    status: Literal["pending", "approved", "rejected"]
    requested_by: str | None
    requested_by_name: str | None = None
    oa_status: OAStatus | None = None
    created_at: datetime
    decided_at: datetime | None


class Approval(ApprovalSummary):
    oa_applicant_open_id: str | None = None
    oa_instance_code: str | None = None
    oa_error: str | None = None
    objects: list[ObjectRef]
    reason: str
    decided_by: str | None
    decision_reason: str | None


class RegexApprovalScope(Input):
    schema_name: PgName = Field(alias="schema")
    pattern: RegexObjectPattern


class AgentApprovalCreate(Input):
    feishu_context: FeishuContext
    objects: Annotated[list[ObjectRef], Field(min_length=1, max_length=50)] | None = None
    regex: RegexApprovalScope | None = None
    reason: OAReason

    @model_validator(mode="after")
    def one_scope(self) -> AgentApprovalCreate:
        if (self.objects is None) == (self.regex is None):
            raise ValueError("Provide exactly one of objects or regex")
        return self


class AgentApproval(UpdatedRecord):
    id: str
    subject_type: SubjectType
    subject_id: str
    status: Literal["pending", "approved", "rejected"]
    oa_status: OAStatus
    oa_instance_code: str | None
    oa_error: str | None
