from datetime import datetime

from sqlalchemy import ARRAY, FetchedValue, Text
from sqlalchemy.orm import Mapped, mapped_column

from gateway.persistence.base import Base, UpdatedRow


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
