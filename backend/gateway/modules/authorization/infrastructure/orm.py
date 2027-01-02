from datetime import datetime

from sqlalchemy import BigInteger, FetchedValue
from sqlalchemy.orm import Mapped, mapped_column

from gateway.persistence.base import Base, UpdatedRow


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
