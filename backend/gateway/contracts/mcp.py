from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from .common import Input, Scalar

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z_][a-z0-9_]{0,62}$")]


class Page(Input):
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=1000000)


class Discovery(Page):
    schema_name: Identifier | None = Field(default=None, alias="schema")
    table: Identifier | None = None
    search: str = Field(default="", max_length=120)


class Object(Page):
    schema_name: Identifier = Field(alias="schema")
    table: Identifier


class Sort(Input):
    column: Identifier
    direction: Literal["asc", "desc"] = "asc"


class Rows(Object):
    columns: list[Identifier] = Field(min_length=1, max_length=64)
    filters: dict[Identifier, Scalar] = Field(default_factory=dict, max_length=32)
    order_by: list[Sort] = Field(default_factory=list, max_length=8)


class Query(Input):
    sql: Annotated[str, StringConstraints(min_length=1, max_length=16384, pattern=r"^[^\x00]*$")]
    parameters: list[Scalar] = Field(default_factory=list, max_length=32)


MODELS: dict[str, type[Input]] = {
    "list_authorized_objects": Discovery,
    "describe_table": Object,
    "read_rows": Rows,
    "query_sql": Query,
}
