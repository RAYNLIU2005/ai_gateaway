from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    field_serializer,
    field_validator,
    model_validator,
)

Role = Literal["owner", "operator", "approver", "auditor"]
SubjectType = Literal["group", "person"]
PermissionStatus = Literal["active", "revoked"]
PermissionSource = Literal["direct", "approval", "regex"]
ChatType = Literal["group", "p2p"]
IDENTIFIER_PATTERN = r"^[A-Za-z0-9_.:-]{1,128}$"
Identifier = Annotated[str, StringConstraints(pattern=IDENTIFIER_PATTERN)]
RecordId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
PgName = Annotated[str, StringConstraints(pattern=r"^[a-z_][a-z0-9_]{0,62}$")]
RegexObjectPattern = Annotated[str, StringConstraints(min_length=1, max_length=256)]
OAReason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=r"^[^\x00]*$"),
]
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


class UpdatedRecord(Output):
    updated_at: datetime | None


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


class Administrator(UpdatedRecord):
    id: str
    username: str
    role: Role
    enabled: bool
    created_at: datetime
    last_login_at: datetime | None


AppCapability = Literal["list_tables", "query_sql", "metadata_read"]
AppStatus = Literal["pending", "enabled", "disabled", "revoked"]
FeishuAppSecret = Annotated[
    str, StringConstraints(min_length=1, max_length=256, pattern=r"^[!-~]+$")
]


class GatewayAppCreate(Input):
    app_id: Annotated[str, StringConstraints(pattern=r"^cli_[A-Za-z0-9_-]{1,124}$")]
    display_name: Name
    category: Name = "未分类"


class GatewayAppUpdate(Input):
    app_secret: FeishuAppSecret | None = Field(
        default=None, repr=False, json_schema_extra={"writeOnly": True}
    )
    display_name: Name
    category: Name | None = None
    status: AppStatus
    enabled_capabilities: Annotated[list[AppCapability], Field(max_length=3)]


class GatewayAppRecord(Output):
    app_id: str
    display_name: str
    category: str
    source_id: str
    status: AppStatus
    enabled_capabilities: list[AppCapability]
    app_secret_configured: bool = False
    active_tokens: int = 0
    last_call_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class GatewayAppPermissionCheck(Input):
    """The check uses the registered application credentials and accepts no overrides."""


class AppCategoryCreate(Input):
    name: Name


class AppCategoryUpdate(Input):
    name: Name


class AppCategoryRecord(UpdatedRecord):
    name: str
    app_count: int
    created_at: datetime


class GatewayAppScope(Output):
    scope_name: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_.:-]{1,200}$")]
    grant_status: Annotated[int, Field(strict=True, ge=1, le=2)]
    scope_type: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")] | None = None


class GatewayAppPermissions(Output):
    scopes: list[GatewayAppScope]


class TokenOptions(Input):
    name: Name
    expires_in_days: Annotated[int, Field(ge=1, le=730)]


class TokenCreate(TokenOptions):
    app_id: Identifier


class Token(UpdatedRecord):
    app_status: AppStatus | None = None
    id: str
    name: str
    app_id: str
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime


class ConnectionToken(Token):
    last_call_at: datetime | None


class IssuedToken(Token):
    token: str


class GatewayConnectionCreate(GatewayAppCreate):
    app_secret: FeishuAppSecret | None = Field(
        default=None, repr=False, json_schema_extra={"writeOnly": True}
    )
    enabled_capabilities: Annotated[list[AppCapability], Field(max_length=3)] = Field(
        default_factory=list
    )
    initial_token: TokenOptions | None = None


class GatewayConnectionCreated(GatewayAppRecord):
    initial_token: IssuedToken | None = None


class FeishuSubjectCreate(Input):
    subject_type: SubjectType
    subject_id: Identifier
    name: Name


class FeishuSubjectPatch(Input):
    name: Name


class FeishuSubject(UpdatedRecord):
    active_objects: int = 0
    grant_sources: int | None = None
    last_request_at: datetime | None = None
    subject_type: SubjectType
    subject_id: str
    name: str
    created_at: datetime | None


class SharedPersonalBinding(Output):
    union_id: str
    app_id: str
    open_id: str
    status: Literal["enabled", "disabled"]
    verified_at: datetime


class SharedPersonalAccess(Output):
    items: list[SharedPersonalBinding]


class ObjectRef(Input):
    schema_name: PgName = Field(alias="schema")
    object_name: PgName


class ApprovedObject(Output):
    schema_name: str = Field(alias="schema")
    object_name: str
    kind: Literal["table", "view"]


CatalogKind = Literal["table", "partitioned_table", "view", "materialized_view", "foreign_table"]


class CatalogObject(Output):
    schema_name: str = Field(alias="schema")
    object_name: str
    kind: CatalogKind
    registered: bool
    discovered: bool
    usage_count: int = Field(ge=0)
    direct_grant_state: Literal["registered", "review_required", "unsupported"]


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


class CatalogSettings(UpdatedRecord):
    excluded_schemas: list[str]
    excluded_prefixes: list[str]


class CatalogSync(UpdatedRecord):
    status: Literal["pending", "ok", "failed"]
    last_attempt_at: datetime | None
    last_success_at: datetime | None


class CatalogPage(Page[CatalogObject]):
    sync: CatalogSync


CatalogGrantStatus = Literal["all", "granted", "ungranted"]


class ScopedCatalogObject(CatalogObject):
    granted: bool


class ScopedCatalogPage(Page[ScopedCatalogObject]):
    sync: CatalogSync


class DirectGrantCreate(Input):
    objects: Annotated[list[ObjectRef], Field(min_length=1, max_length=50)]
    confirm_catalog_review: Annotated[bool, Field(strict=True)] = False


class DirectGrantResult(Output):
    created: int
    existing: int
    audit_event_id: str | None = None


class BatchGrantRevoke(Input):
    grant_ids: Annotated[list[RecordId], Field(min_length=1, max_length=50)]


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


class Grant(UpdatedRecord):
    id: str
    subject_type: SubjectType
    subject_id: str
    schema_name: str = Field(alias="schema")
    object_name: str
    approval_id: str | None
    manual_source: bool
    regex_rule_ids: list[str]
    created_at: datetime
    revoked_at: datetime | None


class PermissionRecord(Grant):
    subject_name: str | None


class GrantedSubjectObject(Grant):
    kind: Literal["table", "view"]


class CatalogGrant(Grant):
    subject_name: str
    status: Literal["effective", "revoked", "object_unregistered"]


class SqlSummary(UpdatedRecord):
    subject_name: str | None = None
    subject_key: str | None = None

    sender_name: str | None
    request_id: str
    agent_name: str | None
    app_id: str | None
    app_name: str | None
    chat_type: ChatType | None
    status: str
    error_code: str | None
    row_count: int | None
    elapsed_ms: int | None
    created_at: datetime


class SqlRecord(SqlSummary):
    referenced_objects: list[str] = Field(default_factory=list)
    identity_source: str = "unknown"

    sender_union_id: str | None
    column_count: int | None
    truncated: bool | None
    chat_id: str | None
    sender_open_id: str | None
    message_id: str | None
    source_id: str | None
    grant_ids: list[str]
    sql_fingerprint: str | None
    policy_version: str | None
    finished_at: datetime | None


class SqlOriginal(Output):
    sql: str


class AuditSummary(Output):
    id: int
    request_id: str | None
    actor: str
    actor_type: Literal[
        "administrator", "agent", "system", "deployment", "anonymous", "unknown"
    ] = "unknown"
    actor_name: str | None = None
    actor_id: str | None = None
    action: str
    resource: str
    created_at: datetime


class AuditEvent(AuditSummary):
    details: dict[str, Any]

    @field_serializer("details")
    def serialize_details(self, details: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in details.items() if key != "tenant_key"}


class FeishuContext(Input):
    chat_type: ChatType
    chat_id: Identifier
    sender_open_id: Identifier
    app_id: Identifier
    message_id: Identifier

    def subject(self) -> tuple[SubjectType, str]:
        if self.chat_type == "group":
            return "group", self.chat_id
        return "person", self.sender_open_id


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


class ErrorDetail(Output):
    code: str
    message: str
    request_id: str


class ErrorResponse(Output):
    error: ErrorDetail


class AuthorizedObjectsQuery(Input):
    feishu_context: FeishuContext


class AuthorizedObjectsResult(Output):
    request_id: str
    items: list[ApprovedObject]


class ExecutionCreate(Input):
    sql: Annotated[str, StringConstraints(min_length=1, max_length=16384, pattern=r"^[^\x00]*$")]
    parameters: Annotated[list[Scalar], Field(max_length=32)] = Field(default_factory=list)
    feishu_context: FeishuContext


class ExecutionResult(Output):
    request_id: str
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool


DashboardRange = Literal["today", "yesterday", "last_3_days", "last_7_days", "last_30_days"]
DashboardGranularity = Literal["hour", "day"]


class DashboardCounts(BaseModel):
    total: int
    succeeded: int = 0
    failed: int = 0
    denied: int = 0
    executing: int = 0
    timed_out: int = 0
    cancelled: int = 0


class DashboardBucket(BaseModel):
    start: datetime
    total: int


class DashboardObject(BaseModel):
    object_schema: str = Field(alias="schema")
    object_name: str
    request_count: int


class DashboardCategory(BaseModel):
    category: str
    total: int
    succeeded: int = 0
    failed: int = 0
    denied: int = 0
    executing: int = 0
    timed_out: int = 0
    cancelled: int = 0


class UsageRank(BaseModel):
    dimension: Literal["app", "group", "person", "sender"]
    key: str
    label: str | None
    total: int


class Dashboard(BaseModel):
    start: datetime
    end: datetime
    median_ms: float | None
    p95_ms: float | None
    usage: list[UsageRank]

    timezone: str
    granularity: DashboardGranularity
    counts: DashboardCounts
    pending_approvals: int
    trend: list[DashboardBucket]
    categories: list[DashboardCategory]
    objects: list[DashboardObject]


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


class GlobalSettings(UpdatedRecord):
    catalog: CatalogSettingsUpdate
    options: dict[str, JsonValue]


class SettingsPatch(Input):
    catalog: CatalogSettingsUpdate | None = None
    options: dict[
        Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.-]{0,63}$")], JsonValue
    ] = Field(default_factory=dict, max_length=100)

    @model_validator(mode="after")
    def validate_options(self) -> SettingsPatch:
        if not self.options and self.catalog is None:
            raise ValueError("No changes supplied")
        if "catalog" in self.options or "\\u0000" in self.model_dump_json():
            raise ValueError("Invalid option")
        return self


class GroupParticipant(Output):
    app_id: str
    chat_id: str
    open_id: str
    union_id: str | None
    name: str | None
    first_seen_at: datetime
    last_seen_at: datetime
