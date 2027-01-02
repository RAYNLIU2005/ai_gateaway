from __future__ import annotations

import asyncio
from collections.abc import Awaitable

from fastapi import Request

from gateway.errors import ApiError
from gateway.schemas import ExecutionResult


async def wait_for_disconnect(request: Request) -> None:
    while not await request.is_disconnected():
        await asyncio.sleep(0.08)


async def with_disconnect(request: Request, work: Awaitable[ExecutionResult]) -> ExecutionResult:
    worker = asyncio.ensure_future(work)
    watcher = asyncio.create_task(wait_for_disconnect(request))
    try:
        done, _ = await asyncio.wait((worker, watcher), return_when=asyncio.FIRST_COMPLETED)
        if worker in done:
            return await worker
        raise ApiError(499, "request_cancelled", "Request disconnected")
    finally:
        watcher.cancel()
        worker.cancel()
        await asyncio.gather(watcher, worker, return_exceptions=True)
