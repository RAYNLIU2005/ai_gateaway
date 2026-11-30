from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psycopg
from psycopg import sql
from psycopg.errors import Diagnostic
from psycopg.rows import dict_row, tuple_row
from psycopg_pool import AsyncConnectionPool, ConnectionPool
from sqlalchemy import Engine, create_engine
from sqlalchemy.pool import NullPool

from .config import Settings

if TYPE_CHECKING:
    from .identity import Directory


class ManagementConnection(psycopg.Connection[Any]):
    _return_orm_lease: Callable[[ManagementConnection], None] | None = None

    def borrow_for_orm(
        self, putconn: Callable[[ManagementConnection], None]
    ) -> ManagementConnection:
        self.row_factory = tuple_row
        self._return_orm_lease = putconn
        return self

    def close(self) -> None:
        putconn = self._return_orm_lease
        if putconn is None:
            super().close()
            return
        # NullPool closes each ORM lease, including broken DBAPI connections.
        # Return broken leases too so psycopg_pool can replace the physical connection.
        self._return_orm_lease = None
        self.row_factory = dict_row
        putconn(self)

    def add_notice_handler(self, callback: Callable[[Diagnostic], None]) -> None:
        # The dialect registers a logging callback on each NullPool checkout.
        # Do not retain callbacks or publish raw server diagnostics in application logs.
        pass


ManagementPool = ConnectionPool[ManagementConnection]
ExecutionPool = AsyncConnectionPool[psycopg.AsyncConnection[tuple[Any, ...]]]


@dataclass(slots=True)
class Services:
    settings: Settings
    directory: Directory
    management: ManagementPool
    execution: ExecutionPool
    execution_slots: asyncio.Semaphore
    management_engine: Engine


MANAGEMENT_OPTIONS = "-c search_path=pg_catalog,gateway -c statement_timeout=4000"


def management_engine(pool: ManagementPool) -> Engine:
    def checkout() -> ManagementConnection:
        return pool.getconn().borrow_for_orm(pool.putconn)

    return create_engine(
        "postgresql+psycopg://",
        creator=checkout,
        poolclass=NullPool,
        hide_parameters=True,
    )


def management_pool(settings: Settings) -> ManagementPool:
    return ConnectionPool(
        settings.management_dsn,
        connection_class=ManagementConnection,
        kwargs={"row_factory": dict_row, "options": MANAGEMENT_OPTIONS, "connect_timeout": 3},
        name="gateway-management",
        min_size=1,
        max_size=settings.management_pool_size,
        max_waiting=24,
        timeout=2,
        open=False,
    )


def execution_pool(settings: Settings) -> ExecutionPool:
    pool = AsyncConnectionPool(
        settings.execution_dsn,
        kwargs={
            "options": (
                "-c search_path=pg_catalog -c default_transaction_read_only=on "
                "-c standard_conforming_strings=on -c client_encoding=UTF8 "
                f"-c statement_timeout={settings.execution_timeout_ms} "
                f"-c lock_timeout={settings.execution_timeout_ms}"
            ),
            "connect_timeout": 3,
        },
        name="gateway-business",
        min_size=0,
        max_size=settings.execution_concurrency,
        max_waiting=settings.execution_concurrency,
        timeout=2,
        open=False,
    )
    return pool


TENANT_BINDING_QUERY = "SELECT 1 FROM gateway.tenant_binding WHERE tenant_key = %s"
TENANT_MISMATCH = "Management database tenant does not match GATEWAY_FEISHU_TENANT_KEY"


def verify_management_tenant(pool: ManagementPool, tenant_key: str) -> None:
    with pool.connection() as conn:
        if conn.execute(TENANT_BINDING_QUERY, (tenant_key,)).fetchone() is None:
            raise RuntimeError(TENANT_MISMATCH)


def migrate(dsn: str, *, expected_database: str, app_role: str, tenant_key: str) -> None:
    """Only called by the explicit migration command, using separate owner credentials."""
    with psycopg.connect(dsn, connect_timeout=3) as conn:
        identity = conn.execute("SELECT current_database(), current_user").fetchone()
        if identity is None or identity[0] != expected_database or identity[1] == app_role:
            raise ValueError("Migration must use the configured management database and owner role")
        conn.execute("SELECT pg_advisory_xact_lock(740617091)")
        conn.execute("CREATE SCHEMA IF NOT EXISTS gateway")
        conn.execute("SET LOCAL search_path TO gateway, pg_catalog")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS gateway.schema_migrations (
              version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        conn.execute("SELECT set_config('gateway.migration_tenant_key', %s, true)", (tenant_key,))
        directory = Path(__file__).resolve().parents[1] / "migrations"
        for path in sorted(directory.glob("[0-9]*.sql")):
            already = conn.execute(
                "SELECT 1 FROM schema_migrations WHERE version = %s", (path.stem,)
            ).fetchone()
            if not already:
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,))
        if conn.execute(TENANT_BINDING_QUERY, (tenant_key,)).fetchone() is None:
            raise ValueError(TENANT_MISMATCH)
        role = sql.Identifier(app_role)
        conn.execute(sql.SQL("REVOKE ALL ON SCHEMA gateway FROM PUBLIC"))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA gateway TO {}").format(role))
        conn.execute(sql.SQL("REVOKE ALL ON gateway.tenant_binding FROM PUBLIC, {}").format(role))
        conn.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA gateway TO {}").format(role))
        conn.execute(
            sql.SQL("""
                GRANT INSERT, UPDATE ON administrators, execution_tokens, feishu_subjects,
                  approvals, object_grants TO {}
            """).format(role)
        )
        conn.execute(
            sql.SQL("GRANT INSERT, UPDATE ON regex_grant_rules, regex_grant_requests TO {}").format(
                role
            )
        )
        conn.execute(
            sql.SQL("GRANT INSERT, UPDATE, DELETE ON regex_grant_sources TO {}").format(role)
        )
        conn.execute(sql.SQL("GRANT INSERT, DELETE ON regex_grant_exclusions TO {}").format(role))
        # Reconcile the ACL even when all schema migrations were already applied.
        conn.execute(sql.SQL("REVOKE UPDATE ON TABLE gateway.sql_requests FROM {}").format(role))
        conn.execute(
            sql.SQL("""
                GRANT INSERT, UPDATE (status, error_code, row_count, column_count, truncated,
                                      elapsed_ms, finished_at)
                ON TABLE gateway.sql_requests TO {}
            """).format(role)
        )
        conn.execute(
            sql.SQL(
                "GRANT INSERT, UPDATE, DELETE ON admin_sessions, login_rate_limits TO {}"
            ).format(role)
        )
        conn.execute(sql.SQL("GRANT INSERT, DELETE ON catalog_objects TO {}").format(role))
        conn.execute(
            sql.SQL(
                "GRANT EXECUTE ON FUNCTION gateway.register_catalog_object(text, text) TO {}"
            ).format(role)
        )
        conn.execute(
            sql.SQL(
                "GRANT UPDATE (last_attempt_at, last_success_at, status, attempted_rules_revision) "
                "ON catalog_sync_state TO {}"
            ).format(role)
        )
        conn.execute(
            sql.SQL(
                "GRANT UPDATE (excluded_schemas, excluded_prefixes, revision) "
                "ON catalog_settings TO {}"
            ).format(role)
        )
        conn.execute(
            sql.SQL("GRANT INSERT (request_id, ciphertext) ON sql_request_originals TO {}").format(
                role
            )
        )
        conn.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION gateway.purge_expired_sql_originals() TO {}").format(
                role
            )
        )
        conn.execute(sql.SQL("GRANT INSERT ON audit_events TO {}").format(role))
        conn.execute(
            sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA gateway TO {}").format(role)
        )
