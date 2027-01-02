from datetime import datetime

from sqlalchemy import FetchedValue
from sqlalchemy.orm import Mapped, mapped_column

from gateway.persistence.base import Base, UpdatedRow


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


class FeishuSubject(UpdatedRow, Base):
    __tablename__ = "feishu_subjects"
    subject_type: Mapped[str] = mapped_column(primary_key=True)
    subject_id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    created_at: Mapped[datetime | None] = mapped_column(server_default=FetchedValue())


class GroupParticipant(Base):
    __tablename__ = "feishu_group_participants"
    app_id: Mapped[str] = mapped_column(primary_key=True)
    chat_id: Mapped[str] = mapped_column(primary_key=True)
    open_id: Mapped[str] = mapped_column(primary_key=True)
    union_id: Mapped[str | None]
    name: Mapped[str | None]
    first_seen_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]
