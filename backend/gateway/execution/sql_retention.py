from __future__ import annotations

import asyncio
import logging

import psycopg
from psycopg_pool import PoolTimeout, TooManyRequests
from starlette.concurrency import run_in_threadpool

from ..db import ManagementPool

log = logging.getLogger("gateway.sql_retention")


def purge(management: ManagementPool) -> None:
    with management.connection() as conn:
        conn.execute("SELECT purge_expired_sql_originals()")
        conn.execute("SELECT purge_enterprise_originals()")


async def run(management: ManagementPool, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await run_in_threadpool(purge, management)
        except (psycopg.Error, PoolTimeout, TooManyRequests):
            log.warning("SQL original retention cleanup failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=300)
        except TimeoutError:
            continue
