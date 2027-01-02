from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

from psycopg import AsyncRawServerCursor
from psycopg.types.json import Jsonb

from gateway.db import Services
from gateway.errors import ApiError
from gateway.modules.execution.contracts import Admission, BoundQuery
from gateway.modules.execution.serialization import json_cell, json_size
from gateway.schemas import ExecutionResult


async def read_business(
    sv: Services, rid: str, admission: Admission, payload: BoundQuery
) -> ExecutionResult:
    settings = sv.settings
    async with asyncio.timeout(settings.execution_timeout_ms / 1000):
        async with sv.execution.connection() as conn, conn.transaction():
            await conn.execute("SET TRANSACTION READ ONLY")
            async with AsyncRawServerCursor(conn, f"gw_{uuid4().hex}") as cursor:
                parameters: list[Any] = list(payload.parameters)
                if admission.metadata_scope is not None:
                    parameters.append(
                        Jsonb(
                            [
                                {"table_schema": key.schema, "table_name": key.name}
                                for key in admission.metadata_scope
                            ]
                        )
                    )
                await cursor.execute(admission.statement, parameters or None)
                columns = [column.name for column in cursor.description or ()]
                base = ExecutionResult(
                    request_id=rid, columns=columns, rows=[], row_count=0, truncated=False
                )
                used = json_size(base.model_dump()) + 12  # room for row-count digits and flags
                if used > settings.max_result_bytes:
                    raise ApiError(
                        422, "result_columns_too_large", "Result columns exceed the response limit"
                    )
                for _ in range(settings.max_rows + 1):
                    row = await cursor.fetchone()
                    if row is None:
                        break
                    if len(base.rows) >= settings.max_rows:
                        base.truncated = True
                        break
                    encoded = [json_cell(cell) for cell in row]
                    used += json_size(encoded) + 1
                    if used > settings.max_result_bytes:
                        base.truncated = True
                        break
                    base.rows.append(encoded)
                base.row_count = len(base.rows)
                return base
