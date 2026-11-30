"""Periodic metadata-only discovery, separate from SQL admission."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from sqlalchemy.exc import DBAPIError
from starlette.concurrency import run_in_threadpool

from .config import Settings
from .db import ManagementPool

log = logging.getLogger("gateway.catalog")
SYNC_LOCK = 740617093
DISCOVERY_QUERY = """
SELECT n.nspname AS schema, c.relname AS object_name,
       CASE c.relkind WHEN 'r' THEN 'table' WHEN 'p' THEN 'partitioned_table'
                      WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized_view'
                      WHEN 'f' THEN 'foreign_table' END AS kind
FROM pg_catalog.pg_class AS c
JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND c.relpersistence <> 't'
  AND lower(left(n.nspname, 3)) <> 'pg_' AND lower(n.nspname) <> 'information_schema'
  AND NOT (n.nspname::text = ANY(%s::text[]))
  AND NOT EXISTS (
    SELECT 1 FROM unnest(%s::text[]) AS rule(prefix)
    WHERE starts_with(n.nspname::text, rule.prefix)
  )
"""


def discover(
    settings: Settings, excluded_schemas: list[str], excluded_prefixes: list[str]
) -> list[dict[str, Any]]:
    # Isolate background metadata work from the execution pool and never use management credentials.
    with psycopg.connect(
        settings.execution_dsn,
        application_name="gateway-catalog",
        connect_timeout=3,
        options=(
            "-c search_path=pg_catalog -c default_transaction_read_only=on -c client_encoding=UTF8 "
            f"-c statement_timeout={settings.execution_timeout_ms} "
            f"-c lock_timeout={settings.execution_timeout_ms}"
        ),
        row_factory=dict_row,
    ) as business:
        return business.execute(DISCOVERY_QUERY, (excluded_schemas, excluded_prefixes)).fetchall()


def sync_if_due(settings: Settings, management: ManagementPool) -> None:
    with management.connection() as conn:
        lock = conn.execute("SELECT pg_try_advisory_xact_lock(%s) AS held", (SYNC_LOCK,)).fetchone()
        if not lock or not lock["held"]:
            return
        rules = conn.execute(
            """
            SELECT excluded_schemas, excluded_prefixes, revision
            FROM catalog_settings JOIN catalog_sync_state USING (id)
            WHERE id=1 AND (
                attempted_rules_revision <> revision OR last_attempt_at IS NULL OR
                last_attempt_at <= clock_timestamp() - make_interval(secs => %s)
            )
            """,
            (settings.catalog_sync_interval_seconds,),
        ).fetchone()
        if not rules:
            return
        try:
            with conn.transaction():
                snapshot = discover(settings, rules["excluded_schemas"], rules["excluded_prefixes"])
                # Fence application of rules and admin edits against snapshot publication.
                conn.execute("SELECT pg_advisory_xact_lock(740617092)")
                conn.execute("DELETE FROM catalog_objects")
                conn.execute(
                    """
                    INSERT INTO catalog_objects (schema, object_name, kind)
                    SELECT schema, object_name, kind FROM jsonb_to_recordset(%s)
                        AS o(schema text, object_name text, kind text)
                    """,
                    (Jsonb(snapshot),),
                )
        except psycopg.Error:
            conn.execute("SELECT pg_advisory_xact_lock(740617092)")
            conn.execute(
                """
                UPDATE catalog_sync_state SET status='failed', last_attempt_at=clock_timestamp(),
                    attempted_rules_revision=%s WHERE id=1
                """,
                (rules["revision"],),
            )
            log.warning("Could not refresh the object catalog; retaining the previous snapshot")
        else:
            conn.execute(
                """
                UPDATE catalog_sync_state SET status='ok', last_attempt_at=statement_timestamp(),
                    last_success_at=statement_timestamp(), attempted_rules_revision=%s WHERE id=1
                """,
                (rules["revision"],),
            )


async def run(
    settings: Settings,
    management: ManagementPool,
    stop: asyncio.Event,
    after_scan: Callable[[], None] | None = None,
) -> None:
    # Check the shared timestamp so startup/restarts and multiple workers do not duplicate scans.
    poll_seconds = min(settings.catalog_sync_interval_seconds, 5)
    while not stop.is_set():
        try:
            await run_in_threadpool(sync_if_due, settings, management)
            if after_scan is not None:
                await run_in_threadpool(after_scan)
        except (psycopg.Error, DBAPIError):
            log.warning("Object catalog or automatic grant reconciliation unavailable")
        try:
            await asyncio.wait_for(stop.wait(), timeout=poll_seconds)
        except TimeoutError:
            pass
