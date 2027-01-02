from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
)

from .common import ChatType, Identifier, Input, Name, Output, Role, SubjectType, UpdatedRecord


class _Login(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[^\x00]+$")]
    password: Annotated[SecretStr, Field(min_length=1, max_length=1024)]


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


class GroupParticipant(Output):
    app_id: str
    chat_id: str
    open_id: str
    union_id: str | None
    name: str | None
    first_seen_at: datetime
    last_seen_at: datetime
