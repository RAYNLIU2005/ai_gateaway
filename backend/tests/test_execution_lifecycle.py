import asyncio
import time
from unittest.mock import AsyncMock, Mock

import psycopg
import pytest

from gateway.errors import ApiError
from gateway.modules.authorization.contracts import GrantSubject
from gateway.modules.authorization.decision import (
    AccessRequest,
    Allowed,
    EmployeeAccess,
    FeishuAccess,
)
from gateway.modules.execution.contracts import Admission, ExecutionOutcome
from gateway.modules.execution.run import run_admitted
from gateway.schemas import ExecutionResult


def admitted(employee: str | None = None) -> Admission:
    context = (
        EmployeeAccess(employee, "instance", "client")
        if employee
        else FeishuAccess("agent", "tenant", "app", "sender", GrantSubject("group", "app", "chat"))
    )
    request = AccessRequest("request", context, "department", "query_sql", 1, frozenset())
    return Admission(Allowed(request, ()), "SELECT 1")


@pytest.mark.parametrize("employee", [None, "employee"])
def test_busy_never_starts_query_and_records_outcome(employee: str | None) -> None:
    services = Mock(settings=Mock(source_id="department"), execution_slots=asyncio.Semaphore(0))
    admission = admitted(employee)
    execute, complete = AsyncMock(), Mock()
    with pytest.raises(ApiError, match="execution_busy"):
        asyncio.run(
            run_admitted(services, "request", admission, execute, time.monotonic(), complete)
        )
    execute.assert_not_called()
    complete.assert_called_once()
    assert complete.call_args.args[2] is admission
    outcome = complete.call_args.args[3]
    assert isinstance(outcome, ExecutionOutcome)
    assert (outcome.status, outcome.code, outcome.row_count) == ("failed", "execution_busy", None)


def test_completion_failure_does_not_retry_query() -> None:
    services = Mock(settings=Mock(source_id="department"), execution_slots=asyncio.Semaphore(1))
    result = ExecutionResult(
        request_id="request", columns=[], rows=[], row_count=0, truncated=False
    )
    execute = AsyncMock(return_value=result)
    complete = Mock(side_effect=psycopg.OperationalError("unavailable"))
    with pytest.raises(ApiError, match="execution_outcome_pending"):
        asyncio.run(
            run_admitted(
                services,
                "request",
                admitted(),
                execute,
                time.monotonic(),
                complete,
            )
        )
    execute.assert_awaited_once()
    complete.assert_called_once()
    assert not services.execution_slots.locked()


@pytest.mark.parametrize("mismatch", ["source", "request"])
def test_wrong_admission_never_opens_database(mismatch: str) -> None:
    services = Mock(settings=Mock(source_id="other" if mismatch == "source" else "department"))
    execute = AsyncMock()
    with pytest.raises(ApiError, match="admission_mismatch"):
        asyncio.run(
            run_admitted(
                services,
                "other" if mismatch == "request" else "request",
                admitted(),
                execute,
                time.monotonic(),
                Mock(),
            )
        )
    execute.assert_not_called()


def test_audit_gets_metrics_only() -> None:
    services = Mock(settings=Mock(source_id="department"), execution_slots=asyncio.Semaphore(1))
    value = ExecutionResult(
        request_id="request", columns=["count"], rows=[], row_count=0, truncated=False
    )
    complete = Mock()
    result = asyncio.run(
        run_admitted(
            services,
            "request",
            admitted(),
            AsyncMock(return_value=value),
            time.monotonic(),
            complete,
        )
    )
    assert result is value
    outcome = complete.call_args.args[-1]
    assert outcome == ExecutionOutcome("succeeded", None, outcome.elapsed_ms, 0, 1, False)
    assert not hasattr(outcome, "rows") and not hasattr(outcome, "columns")


@pytest.mark.parametrize(
    "exc,status", [(TimeoutError(), "timed_out"), (asyncio.CancelledError(), "cancelled")]
)
def test_timeout_and_cancel_are_recorded_once(exc: BaseException, status: str) -> None:
    services = Mock(settings=Mock(source_id="department"), execution_slots=asyncio.Semaphore(1))
    complete = Mock()
    with pytest.raises(asyncio.CancelledError if status == "cancelled" else ApiError):
        asyncio.run(
            run_admitted(
                services,
                "request",
                admitted(),
                AsyncMock(side_effect=exc),
                time.monotonic(),
                complete,
            )
        )
    complete.assert_called_once()
    assert complete.call_args.args[-1].status == status
