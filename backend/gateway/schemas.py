from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Role = Literal["owner", "operator", "approver", "auditor"]
SubjectType = Literal["group", "person"]
ChatType = Literal["group", "p2p"]
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,128}$")]
RecordId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
PgName = Annotated[str, StringConstraints(pattern=r"^[a-z_][a-z0-9_]{0,62}$")]
Scalar = (
    Annotated[str, StringConstraints(max_length=8192, pattern=r"^[^\x00]*$")]
    | Annotated[int, Field(ge=-(2**63), le=2**63 - 1)]
    | float
    | bool
    | None
)


class Input(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", allow_inf_nan=False, str_max_length=32768
    )


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


T = TypeVar("T")


class Page(Output, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class AdministratorCreate(Input):
    username: Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[^\x00]+$")]
    role: Role


class AdministratorPatch(Input):
    role: Role | None = None
    enabled: bool | None = None


class Administrator(Output):
    id: str
    username: str
    role: Role
    enabled: bool
    created_at: datetime
    last_login_at: datetime | None


class TokenCreate(Input):
    name: Name
    app_id: Identifier
    tenant_key: Identifier
    expires_in_days: Annotated[int, Field(ge=1, le=90)]


class Token(Output):
    id: str
    name: str
    app_id: str
    tenant_key: str
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime


class IssuedToken(Token):
    token: str


class GroupCreate(Input):
    app_id: Identifier
    tenant_key: Identifier
    chat_id: Identifier
    name: Name
    enabled: bool = False


class GroupPatch(Input):
    name: Name | None = None
    enabled: bool | None = None


class Group(Output):
    id: str
    app_id: str
    tenant_key: str
    chat_id: str
    name: str
    enabled: bool


class ObjectRef(Input):
    schema_name: PgName = Field(alias="schema")
    object_name: PgName


class ApprovedObject(Output):
    schema_name: str = Field(alias="schema")
    object_name: str
    kind: Literal["table", "view"]


class CatalogObject(Output):
    schema_name: str = Field(alias="schema")
    object_name: str
    kind: Literal["table", "partitioned_table", "view", "materialized_view", "foreign_table"]
    registered: bool
    discovered: bool


CatalogSchemaRule = Annotated[
    str, StringConstraints(min_length=1, max_length=63, pattern=r"^[^\x00\r\n]+$")
]


class CatalogSettingsUpdate(Input):
    excluded_schemas: Annotated[list[CatalogSchemaRule], Field(max_length=100)]
    excluded_prefixes: Annotated[list[CatalogSchemaRule], Field(max_length=100)]

    @field_validator("excluded_schemas", "excluded_prefixes")
    @classmethod
    def validate_rules(cls, values: list[str]) -> list[str]:
        if any(not value.strip() or len(value.encode("utf-8")) > 63 for value in values):
            raise ValueError("Schema rules must not be blank or exceed 63 UTF-8 bytes")
        return list(dict.fromkeys(values))


class CatalogSettings(Output):
    excluded_schemas: list[str]
    excluded_prefixes: list[str]


class CatalogSync(Output):
    status: Literal["pending", "ok", "failed"]
    last_attempt_at: datetime | None
    last_success_at: datetime | None


class CatalogPage(Page[CatalogObject]):
    sync: CatalogSync


class ApprovalCreate(Input):
    subject_type: SubjectType
    app_id: Identifier
    tenant_key: Identifier
    subject_id: Identifier
    objects: Annotated[list[ObjectRef], Field(min_length=1, max_length=50)]
    reason: Reason


class DecisionCreate(Input):
    decision: Literal["approved", "rejected"]
    reason: Reason


class ApprovalSummary(Output):
    id: str
    subject_type: SubjectType
    app_id: str
    tenant_key: str
    subject_id: str
    status: Literal["pending", "approved", "rejected"]
    requested_by: str
    created_at: datetime
    decided_at: datetime | None


class Approval(ApprovalSummary):
    objects: list[ObjectRef]
    reason: str
    decided_by: str | None
    decision_reason: str | None


class Grant(Output):
    id: str
    subject_type: SubjectType
    app_id: str
    tenant_key: str
    subject_id: str
    schema_name: str = Field(alias="schema")
    object_name: str
    approval_id: str
    created_at: datetime
    revoked_at: datetime | None


class CatalogGrant(Grant):
    group_name: str | None
    status: Literal["effective", "group_disabled", "revoked", "object_unregistered"]


class SqlSummary(Output):
    request_id: str
    agent_name: str | None
    chat_type: ChatType | None
    status: str
    error_code: str | None
    row_count: int | None
    elapsed_ms: int | None
    created_at: datetime


class SqlRecord(SqlSummary):
    app_id: str | None
    tenant_key: str | None
    chat_id: str | None
    sender_open_id: str | None
    message_id: str | None
    source_id: str | None
    grant_ids: list[str]
    sql_fingerprint: str | None
    policy_version: str | None
    finished_at: datetime | None


class AuditSummary(Output):
    id: int
    request_id: str | None
    actor: str
    action: str
    resource: str
    created_at: datetime


class AuditEvent(AuditSummary):
    details: dict[str, Any]


class FeishuContext(Input):
    chat_type: ChatType
    chat_id: Identifier
    sender_open_id: Identifier
    app_id: Identifier
    tenant_key: Identifier
    message_id: Identifier

    def subject(self) -> tuple[SubjectType, str]:
        if self.chat_type == "group":
            return "group", self.chat_id
        return "person", self.sender_open_id


class ExecutionCreate(Input):
    data_source_id: Identifier
    sql: Annotated[str, StringConstraints(min_length=1, max_length=16384, pattern=r"^[^\x00]*$")]
    parameters: Annotated[list[Scalar], Field(max_length=32)] = Field(default_factory=list)
    feishu_context: FeishuContext


class ExecutionResult(Output):
    request_id: str
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
