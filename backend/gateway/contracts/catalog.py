from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    Field,
    StringConstraints,
    field_validator,
)

from .common import Input, Output, Page, PgName, UpdatedRecord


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
