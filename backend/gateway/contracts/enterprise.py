from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from .common import Input
from .mcp import Identifier

Version = Annotated[int, Field(ge=1)]
Reason = Annotated[str, Field(min_length=1, max_length=300, pattern=r"[^\s]")]


class Versioned(Input):
    version: Version


class EmployeeStatus(Versioned):
    enabled: bool


class ObjectRef(Input):
    schema_name: Identifier = Field(alias="schema")
    table: Identifier


class Direct(ObjectRef, Versioned):
    reason: Reason


class Visibility(ObjectRef):
    discoverable: bool


class Application(ObjectRef):
    reason: Reason
    submission_key: UUID


class Policy(Versioned):
    enabled: bool
    tools: list[Literal["list_authorized_objects", "describe_table", "read_rows", "query_sql"]] = (
        Field(max_length=4)
    )
