from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import (
    Field,
)

from .approvals import OAStatus, RegexApprovalScope
from .common import Identifier, Input, OAReason, Output, PgName, RegexObjectPattern, SubjectType


class RegexGrantDraft(Input):
    schema_name: PgName = Field(alias="schema")
    pattern: RegexObjectPattern


class RegexGrantPreviewInput(RegexGrantDraft):
    app_id: Identifier | None = None


class RegexGrantCreate(RegexGrantDraft):
    pass


class RegexGrantChange(Input):
    pattern: RegexObjectPattern


class RegexGrantPreviewObject(Output):
    object_name: str
    kind: Literal["table", "view"]
    state: Literal["effective", "will_grant"]
    previously_revoked: bool


class RegexGrantOptions(Output):
    app_id: str | None
    apps: list[str]
    schemas: list[str]


class RegexGrantRule(Output):
    id: str
    app_id: str | None
    schema_name: str = Field(alias="schema")
    active_pattern: str | None
    active_generation: int | None
    approved_pattern: str | None
    requested_pattern: str | None
    oa_status: Literal["pending", "approved", "rejected", "canceled", "deleted", "blocked"] | None
    oa_error: str | None
    oa_instance_code: str | None
    last_sync_at: datetime | None
    last_sync_error: str | None
    schema_allowed: bool
    catalog_status: Literal["pending", "ok", "failed"]


class RegexGrantRuleSummary(RegexGrantRule):
    subject_type: SubjectType
    subject_id: str
    subject_name: str | None = None


class RegexGrantRequest(Output):
    id: str
    generation: int
    pattern: str
    operation: Literal["set_pattern", "restore"]
    object_name: str | None
    status: Literal["pending", "approved", "rejected", "canceled", "deleted", "blocked"]
    oa_instance_code: str | None
    oa_error: str | None
    created_at: datetime
    decided_at: datetime | None


class RegexApprovalCreate(RegexGrantDraft):
    app_id: Identifier
    subject_type: SubjectType
    subject_id: Identifier
    reason: OAReason


class RegexApprovalSummary(RegexGrantRequest):
    rule_id: str
    subject_type: SubjectType
    subject_id: str
    subject_name: str | None
    schema_name: str = Field(alias="schema")
    app_id: str
    requested_by: str | None
    requested_by_name: str | None = None


class RegexApprovalRecord(RegexApprovalSummary):
    oa_applicant_open_id: str
    reason: str | None


class AgentRegexApproval(Output):
    id: str
    rule_id: str
    subject_type: SubjectType
    subject_id: str
    regex: RegexApprovalScope
    status: Literal["pending", "approved", "rejected"]
    oa_status: OAStatus
    oa_instance_code: str | None
    oa_error: str | None
