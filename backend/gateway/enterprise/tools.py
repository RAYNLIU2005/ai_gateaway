"""Only the four published tools may construct a business query."""

from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints

from ..errors import ApiError
from ..schemas import Input, Scalar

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


@dataclass(frozen=True)
class Statement:
    sql: str = field(repr=False)
    parameters: list[Any] = field(repr=False)


def build(args: Input) -> Statement:
    if isinstance(args, Query):
        return Statement(args.sql, args.parameters)
    if not isinstance(args, Object):
        raise ApiError(422, "invalid_tool", "Expected query tool")
    if not isinstance(args, Rows):
        return Statement(
            """SELECT column_name,data_type,is_nullable FROM information_schema.columns
            WHERE table_schema=$1 AND table_name=$2 ORDER BY ordinal_position LIMIT $3 OFFSET $4""",
            [args.schema_name, args.table, args.limit, args.offset],
        )
    if len(set(args.columns)) != len(args.columns):
        raise ApiError(422, "duplicate_columns", "Duplicate column")
    columns = ", ".join(f'"{name}"' for name in args.columns)
    parts = [f'SELECT {columns} FROM "{args.schema_name}"."{args.table}"']
    values: list[Any] = []
    conditions = []
    for key, value in args.filters.items():
        if value is None:
            conditions.append(f'"{key}" IS NULL')
        else:
            values.append(value)
            conditions.append(f'"{key}" = ${len(values)}')
    if conditions:
        parts.append("WHERE " + " AND ".join(conditions))
    if args.order_by:
        parts.append("ORDER BY " + ", ".join(f'"{s.column}" {s.direction}' for s in args.order_by))
    parts.append(f"LIMIT ${len(values) + 1} OFFSET ${len(values) + 2}")
    return Statement(" ".join(parts), [*values, args.limit, args.offset])


def definitions(enabled: list[str]) -> list[dict[str, Any]]:
    return [
        {
            "name": name,
            "inputSchema": model.model_json_schema(),
            "annotations": {"readOnlyHint": True, "destructiveHint": False},
        }
        for name, model in MODELS.items()
        if name in enabled
    ]
