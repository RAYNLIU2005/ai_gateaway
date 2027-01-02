from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, FetchedValue
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from gateway.persistence.base import Base, UpdatedRow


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
