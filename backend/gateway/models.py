"""Mappings of the existing gateway schema; SQL migrations own all DDL and ACLs."""

from datetime import datetime
from typing import Any

from sqlalchemy import ARRAY, BigInteger, DateTime, FetchedValue, Identity, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


class UpdatedRow:
    __mapper_args__ = {"eager_defaults": True}

    updated_at: Mapped[datetime | None] = mapped_column(
        server_default=FetchedValue(), server_onupdate=FetchedValue()
    )


class Administrator(UpdatedRow, Base):
    __tablename__ = "administrators"
    id: Mapped[str] = mapped_column(primary_key=True)
    directory_id: Mapped[str]
    entry_uuid: Mapped[str]
    username: Mapped[str]
    role: Mapped[str]
    enabled: Mapped[bool] = mapped_column(server_default=FetchedValue())
    created_at: Mapped[datetime] = mapped_column(server_default=FetchedValue())
    last_login_at: Mapped[datetime | None]


class AdminSession(Base):
    __tablename__ = "admin_sessions"
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    administrator_id: Mapped[str]


class ExecutionToken(UpdatedRow, Base):
    __tablename__ = "execution_tokens"
    id: Mapped[str] = mapped_column(primary_key=True)
    token_hash: Mapped[str]
    name: Mapped[str]
    app_id: Mapped[str]
    created_by: Mapped[str]
    expires_at: Mapped[datetime]
    deleted_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=FetchedValue())


class GatewayApp(Base):
    __tablename__ = "gateway_apps"
    app_secret_ciphertext: Mapped[bytes | None] = mapped_column(deferred=True)
    app_id: Mapped[str] = mapped_column(primary_key=True)
    tenant_key: Mapped[str]
    display_name: Mapped[str]
    category: Mapped[str]
    source_id: Mapped[str]
    status: Mapped[str]
    enabled_capabilities: Mapped[list[str]] = mapped_column(ARRAY(Text()))
    created_at: Mapped[datetime] = mapped_column(server_default=FetchedValue())
    updated_at: Mapped[datetime] = mapped_column(server_default=FetchedValue())
    created_by: Mapped[str]
    updated_by: Mapped[str]


class GatewayAppCategory(UpdatedRow, Base):
    __tablename__ = "gateway_app_categories"
    name: Mapped[str] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=FetchedValue())
    created_by: Mapped[str | None]
    updated_by: Mapped[str | None]


class FeishuSubject(UpdatedRow, Base):
    __tablename__ = "feishu_subjects"
    subject_type: Mapped[str] = mapped_column(primary_key=True)
    subject_id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    created_at: Mapped[datetime | None] = mapped_column(server_default=FetchedValue())


class ApprovedObject(Base):
    __tablename__ = "approved_objects"
    schema: Mapped[str] = mapped_column(primary_key=True)
    object_name: Mapped[str] = mapped_column(primary_key=True)
    kind: Mapped[str]


class Approval(UpdatedRow, Base):
    __tablename__ = "approvals"
    id: Mapped[str] = mapped_column(primary_key=True)
    subject_type: Mapped[str]
    app_id: Mapped[str]
    tenant_key: Mapped[str]
    subject_id: Mapped[str]
    objects: Mapped[list[dict[str, str]]] = mapped_column(JSONB)
    reason: Mapped[str]
    status: Mapped[str] = mapped_column(server_default=FetchedValue())
    requested_by: Mapped[str | None]
    decided_by: Mapped[str | None]
    decision_reason: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=FetchedValue())
    decided_at: Mapped[datetime | None]

    oa_token_id: Mapped[str | None]
    oa_applicant_open_id: Mapped[str | None]
    oa_chat_id: Mapped[str | None]
    oa_message_id: Mapped[str | None]
    oa_definition_code: Mapped[str | None]
    oa_form: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    oa_instance_code: Mapped[str | None]
    oa_status: Mapped[str | None]
    oa_error: Mapped[str | None]
    oa_next_attempt_at: Mapped[datetime | None]
    oa_attempt: Mapped[int] = mapped_column(server_default=FetchedValue())


class ObjectGrant(UpdatedRow, Base):
    __tablename__ = "object_grants"
    id: Mapped[str] = mapped_column(primary_key=True)
    subject_type: Mapped[str]
    subject_id: Mapped[str]
    schema: Mapped[str]
    object_name: Mapped[str]
    approval_id: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=FetchedValue())
    revoked_at: Mapped[datetime | None]
    manual_source: Mapped[bool] = mapped_column(server_default=FetchedValue())
    explicitly_revoked: Mapped[bool] = mapped_column(server_default=FetchedValue())


class SqlRequest(UpdatedRow, Base):
    __tablename__ = "sql_requests"
    request_id: Mapped[str] = mapped_column(primary_key=True)
    agent_name: Mapped[str | None]
    token_id: Mapped[str | None]
    app_id: Mapped[str | None]
    tenant_key: Mapped[str | None]
    chat_type: Mapped[str | None]
    chat_id: Mapped[str | None]
    sender_open_id: Mapped[str | None]
    sender_name: Mapped[str | None]
    sender_union_id: Mapped[str | None]
    message_id: Mapped[str | None]
    source_id: Mapped[str | None]
    grant_ids: Mapped[list[str]] = mapped_column(JSONB)
    status: Mapped[str]
    error_code: Mapped[str | None]
    sql_fingerprint: Mapped[str | None]
    policy_version: Mapped[str | None]
    row_count: Mapped[int | None]
    column_count: Mapped[int | None]
    truncated: Mapped[bool | None]
    elapsed_ms: Mapped[int | None]
    created_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    request_id: Mapped[str | None]
    actor: Mapped[str]
    action: Mapped[str]
    resource: Mapped[str]
    details: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=FetchedValue())


class RegexGrantRule(Base):
    __tablename__ = "regex_grant_rules"
    id: Mapped[str] = mapped_column(primary_key=True)
    subject_type: Mapped[str]
    subject_id: Mapped[str]
    app_id: Mapped[str | None]
    schema: Mapped[str]
    generation: Mapped[int] = mapped_column(BigInteger, server_default=FetchedValue())
    active_pattern: Mapped[str | None]
    active_generation: Mapped[int | None] = mapped_column(BigInteger)
    approved_pattern: Mapped[str | None]
    last_snapshot_at: Mapped[datetime | None]
    last_sync_at: Mapped[datetime | None]
    last_sync_error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=FetchedValue())


class RegexGrantSource(Base):
    __tablename__ = "regex_grant_sources"
    rule_id: Mapped[str] = mapped_column(primary_key=True)
    object_name: Mapped[str] = mapped_column(primary_key=True)
    grant_id: Mapped[str]


class RegexGrantRequest(Base):
    __tablename__ = "regex_grant_requests"
    id: Mapped[str] = mapped_column(primary_key=True)
    rule_id: Mapped[str]
    generation: Mapped[int] = mapped_column(BigInteger)
    operation: Mapped[str]
    pattern: Mapped[str]
    object_name: Mapped[str | None]
    tenant_key: Mapped[str]
    app_id: Mapped[str]
    requested_by: Mapped[str | None]
    reason: Mapped[str | None]
    oa_token_id: Mapped[str | None]
    oa_chat_id: Mapped[str | None]
    oa_message_id: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default=FetchedValue())
    oa_definition_code: Mapped[str]
    oa_applicant_open_id: Mapped[str]
    oa_form: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    oa_instance_code: Mapped[str | None]
    oa_error: Mapped[str | None]
    oa_next_attempt_at: Mapped[datetime | None] = mapped_column(server_default=FetchedValue())
    oa_attempt: Mapped[int] = mapped_column(server_default=FetchedValue())
    created_at: Mapped[datetime] = mapped_column(server_default=FetchedValue())
    decided_at: Mapped[datetime | None]


class GroupParticipant(Base):
    __tablename__ = "feishu_group_participants"
    app_id: Mapped[str] = mapped_column(primary_key=True)
    chat_id: Mapped[str] = mapped_column(primary_key=True)
    open_id: Mapped[str] = mapped_column(primary_key=True)
    union_id: Mapped[str | None]
    name: Mapped[str | None]
    first_seen_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]
