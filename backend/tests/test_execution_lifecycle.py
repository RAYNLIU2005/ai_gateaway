import asyncio
import time
from unittest.mock import AsyncMock, Mock

import psycopg
import pytest

from gateway.errors import ApiError
from gateway.modules.execution.contracts import Admission
from gateway.modules.execution.run import run_admitted
from gateway.schemas import ExecutionResult


@pytest.mark.parametrize("employee", [None, "employee"])
def test_busy_never_starts_query_and_records_outcome(employee: str | None) -> None:
    services = Mock(execution_slots=asyncio.Semaphore(0))
    admission = Admission("agent", "SELECT 1", None, employee)
    execute, complete = AsyncMock(), Mock()
    with pytest.raises(ApiError, match="execution_busy"):
        asyncio.run(
            run_admitted(services, "request", admission, execute, time.monotonic(), complete)
        )
    execute.assert_not_called()
    complete.assert_called_once()
    assert complete.call_args.args[2:6] == (admission, "failed", "execution_busy", None)


def test_completion_failure_does_not_retry_query() -> None:
    services = Mock(execution_slots=asyncio.Semaphore(1))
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
                Admission("agent", "SELECT 1", None),
                execute,
                time.monotonic(),
                complete,
            )
        )
    execute.assert_awaited_once()
    complete.assert_called_once()
    assert not services.execution_slots.locked()
