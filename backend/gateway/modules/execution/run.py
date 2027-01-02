from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

import psycopg
from psycopg.errors import QueryCanceled
from psycopg_pool import PoolTimeout, TooManyRequests
from starlette.concurrency import run_in_threadpool

from gateway.db import Services
from gateway.errors import ApiError
from gateway.modules.execution.contracts import Admission, ExecutionOutcome, TerminalStatus
from gateway.schemas import ExecutionResult

log = logging.getLogger("gateway.execution")


Completion = Callable[[Services, str, Admission, ExecutionOutcome], None]


async def run_admitted(
    sv: Services,
    rid: str,
    admission: Admission,
    execute: Callable[[], Awaitable[ExecutionResult]],
    started: float,
    complete: Completion,
) -> ExecutionResult:
    if (
        admission.decision.request.request_id != rid
        or admission.decision.request.source != sv.settings.source_id
    ):
        raise ApiError(403, "admission_mismatch", "Admission does not match request")
    status: TerminalStatus = "failed"
    error: ApiError | None = None
    result: ExecutionResult | None = None
    try:
        if sv.execution_slots.locked():
            raise ApiError(429, "execution_busy", "Execution capacity reached")
        async with sv.execution_slots:
            result = await execute()
            status = "succeeded"
    except ApiError as exc:
        status = "cancelled" if exc.status == 499 else "failed"
        error = exc
    except (TimeoutError, QueryCanceled):
        status = "timed_out"
        error = ApiError(504, "execution_timed_out", "The business query timed out")
    except (psycopg.OperationalError, PoolTimeout, TooManyRequests) as exc:
        log.warning(
            "business query unavailable request_id=%s error_type=%s detail=%s",
            rid,
            type(exc).__name__,
            str(exc),
            exc_info=True,
        )
        error = ApiError(503, "execution_unavailable", "The business database is unavailable")
    except (psycopg.Error, ValueError, UnicodeError, OverflowError):
        error = ApiError(422, "query_failed", "The business database could not run this query")
    except asyncio.CancelledError:
        try:
            await asyncio.wait_for(
                run_in_threadpool(
                    complete,
                    sv,
                    rid,
                    admission,
                    ExecutionOutcome(
                        "cancelled", "request_cancelled", int((time.monotonic() - started) * 1000)
                    ),
                ),
                timeout=6,
            )
        except (asyncio.CancelledError, TimeoutError, psycopg.Error, PoolTimeout, TooManyRequests):
            log.error("cancelled execution outcome requires reconciliation request_id=%s", rid)
        raise
    outcome = ExecutionOutcome(
        status,
        error.code if error else None,
        int((time.monotonic() - started) * 1000),
        result.row_count if result else None,
        len(result.columns) if result else None,
        result.truncated if result else None,
    )
    try:
        await run_in_threadpool(complete, sv, rid, admission, outcome)
    except (psycopg.Error, PoolTimeout, TooManyRequests) as exc:
        log.error(
            "execution outcome requires reconciliation request_id=%s error_type=%s detail=%s",
            rid,
            type(exc).__name__,
            str(exc),
            exc_info=True,
        )
        raise ApiError(
            503, "execution_outcome_pending", "Execution outcome requires reconciliation"
        ) from None
    if error:
        raise error
    assert result is not None
    return result
