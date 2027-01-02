"""Bind the shared execution lifecycle to request cancellation and the read-only pool."""

from fastapi import Request

from gateway.db import Services
from gateway.infrastructure.database.warehouse import read_business
from gateway.modules.execution.contracts import Admission, BoundQuery
from gateway.modules.execution.run import Completion
from gateway.modules.execution.run import run_admitted as run
from gateway.schemas import ExecutionResult

from .disconnect import with_disconnect


async def run_admitted(
    sv: Services,
    rid: str,
    admission: Admission,
    payload: BoundQuery,
    request: Request,
    started: float,
    complete: Completion,
) -> ExecutionResult:
    # Defer connection acquisition until the shared runner holds a capacity slot.
    async def execute() -> ExecutionResult:
        return await with_disconnect(request, read_business(sv, rid, admission, payload))

    return await run(sv, rid, admission, execute, started, complete)
