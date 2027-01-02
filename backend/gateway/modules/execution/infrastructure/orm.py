from datetime import datetime

from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from gateway.persistence.base import Base, UpdatedRow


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
