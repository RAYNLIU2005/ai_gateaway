from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    Field,
)

from .catalog import ObjectRef
from .common import Input, Output, RecordId, SubjectType, UpdatedRecord


class DirectGrantCreate(Input):
    objects: Annotated[list[ObjectRef], Field(min_length=1, max_length=50)]
    confirm_catalog_review: Annotated[bool, Field(strict=True)] = False


class DirectGrantResult(Output):
    created: int
    existing: int
    audit_event_id: str | None = None


class BatchGrantRevoke(Input):
    grant_ids: Annotated[list[RecordId], Field(min_length=1, max_length=50)]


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
