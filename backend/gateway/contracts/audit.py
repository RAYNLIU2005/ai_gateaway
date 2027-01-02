from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import (
    Field,
    field_serializer,
)

from .common import ChatType, Output, UpdatedRecord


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
