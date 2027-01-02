"""Only the four published tools may construct a business query."""

from typing import Any

from gateway.contracts.mcp import MODELS as MODELS
from gateway.contracts.mcp import Discovery as Discovery
from gateway.contracts.mcp import Identifier as Identifier
from gateway.contracts.mcp import Object as Object
from gateway.contracts.mcp import Page as Page
from gateway.contracts.mcp import Query as Query
from gateway.contracts.mcp import Rows as Rows
from gateway.contracts.mcp import Sort as Sort
from gateway.modules.execution.contracts import Statement as Statement

from ..errors import ApiError
from ..schemas import Input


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
