from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psycopg
from psycopg import sql
from psycopg.errors import Diagnostic
from psycopg.rows import dict_row, tuple_row
from psycopg_pool import AsyncConnectionPool, ConnectionPool
from sqlalchemy import Engine, create_engine
from sqlalchemy.pool import NullPool

from .config import Settings, validate_management_schema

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
    active_mcp_employees: set[str] = field(default_factory=set)


def management_options(settings: Settings) -> str:
    # The schema name has already been validated by Settings. Place pg_temp last.
    return f'-c search_path=pg_catalog,"{settings.management_schema}",pg_temp -c statement_timeout=4000'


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
        kwargs={
            "row_factory": dict_row,
            "options": management_options(settings),
            "connect_timeout": 3,
        },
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


TENANT_BINDING_QUERY = sql.SQL("SELECT 1 FROM {}.tenant_binding WHERE tenant_key = %s")
TENANT_MISMATCH = "Management database tenant does not match GATEWAY_FEISHU_TENANT_KEY"


def verify_management_tenant(pool: ManagementPool, tenant_key: str, schema_name: str) -> None:
    with pool.connection() as conn:
        if (
            conn.execute(
                TENANT_BINDING_QUERY.format(sql.Identifier(schema_name)), (tenant_key,)
            ).fetchone()
            is None
        ):
            raise RuntimeError(TENANT_MISMATCH)


# Do not grant rights on unrelated objects even if the schema is shared.
MANAGEMENT_RELATIONS = (
    "schema_migrations",
    "tenant_binding",
    "administrators",
    "admin_sessions",
    "login_rate_limits",
    "execution_tokens",
    "gateway_apps",
    "gateway_app_categories",
    "feishu_subjects",
    "feishu_group_participants",
    "feishu_user_mapping",
    "approved_objects",
    "approvals",
    "object_grants",
    "sql_requests",
    "sql_request_originals",
    "audit_events",
    "catalog_objects",
    "object_catalog",
    "catalog_sync_state",
    "settings",
    "direct_grant_catalog",
    "object_usage_counts",
    "regex_grant_rules",
    "regex_grant_sources",
    "regex_grant_requests",
    "enterprise_users",
    "enterprise_instances",
    "mcp_policy",
    "enterprise_visibility",
    "enterprise_applications",
    "enterprise_grants",
    "enterprise_access",
    "mcp_calls",
    "enterprise_queries",
    "enterprise_originals",
)
# Historical migrations qualify objects (including inside stored function bodies).
# The two-part GUC name is not an object name and must remain unchanged.
MIGRATION_SCHEMA_PREFIX = re.compile(r"\bgateway\.(?!migration_tenant_key\b)")


def migrate(
    dsn: str,
    *,
    expected_database: str,
    tenant_key: str,
    schema_name: str = "public",
    app_role: str | None = None,
) -> None:
    """Migrate as the configured management role, or maintain a split-role installation."""
    validate_management_schema(schema_name)
    schema = sql.Identifier(schema_name)
    with psycopg.connect(
        dsn, connect_timeout=3, options="-c search_path=pg_catalog,pg_temp"
    ) as conn:
        identity = conn.execute("SELECT current_database(), current_user").fetchone()
        if identity is None or identity[0] != expected_database or identity[1] == app_role:
            raise ValueError("Migration must use the configured management database and owner role")
        conn.execute("SELECT pg_advisory_xact_lock(740617091)")
        exists, legacy_exists, has_history, has_binding = conn.execute(
            "SELECT to_regnamespace(%s) IS NOT NULL, "
            "to_regclass('gateway.schema_migrations') IS NOT NULL, "
            "to_regclass(%s) IS NOT NULL, to_regclass(%s) IS NOT NULL",
            (
                schema.as_string(conn),
                sql.Identifier(schema_name, "schema_migrations").as_string(conn),
                sql.Identifier(schema_name, "tenant_binding").as_string(conn),
            ),
        ).fetchone() or (False, False, False, False)
        if schema_name != "gateway" and legacy_exists and not has_history:
            raise ValueError(
                "Existing gateway management schema: set GATEWAY_MANAGEMENT_DB_SCHEMA=gateway"
            )
        if schema_name != "gateway" and has_history and not has_binding:
            raise ValueError(
                "Selected schema already contains an unrelated schema_migrations table"
            )
        if not exists:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        if app_role is not None and schema_name != "public":
            conn.execute(sql.SQL("REVOKE ALL ON SCHEMA {} FROM PUBLIC").format(schema))
            conn.execute(
                sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema, sql.Identifier(app_role))
            )
        usage, can_create = conn.execute(
            "SELECT has_schema_privilege(%s, %s, 'USAGE'), has_schema_privilege(%s, %s, 'CREATE')",
            (app_role or identity[1], schema_name, app_role or identity[1], schema_name),
        ).fetchone() or (False, True)
        if not usage or can_create != (app_role is None):
            if app_role is None:
                raise ValueError("Management owner role requires schema USAGE and CREATE")
            raise ValueError(
                "Management runtime role requires schema USAGE but must not have CREATE"
            )
        # Historical unqualified DDL must create objects in the selected schema.
        conn.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog, pg_temp").format(schema))
        conn.execute(
            sql.SQL("""
            CREATE TABLE IF NOT EXISTS {}.schema_migrations (
              version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now()
            )
        """).format(schema)
        )
        conn.execute("SELECT set_config('gateway.migration_tenant_key', %s, true)", (tenant_key,))
        directory = Path(__file__).resolve().parents[1] / "migrations"
        schema_prefix = schema.as_string(conn) + "."
        for path in sorted(directory.glob("[0-9]*.sql")):
            already = conn.execute(
                "SELECT 1 FROM schema_migrations WHERE version = %s", (path.stem,)
            ).fetchone()
            if not already:
                body = MIGRATION_SCHEMA_PREFIX.sub(
                    lambda _: schema_prefix, path.read_text(encoding="utf-8")
                )
                conn.execute(body)
                conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,))
        if conn.execute(TENANT_BINDING_QUERY.format(schema), (tenant_key,)).fetchone() is None:
            raise ValueError(TENANT_MISMATCH)
        if app_role is None:
            owned = conn.execute(
                """SELECT count(*) FROM pg_class AS c JOIN pg_namespace AS n ON n.oid=c.relnamespace
                   WHERE n.nspname=%s AND c.relname=ANY(%s)
                     AND c.relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user)""",
                (schema_name, [*MANAGEMENT_RELATIONS, "audit_events_id_seq"]),
            ).fetchone()
            if owned != (len(MANAGEMENT_RELATIONS) + 1,):
                raise ValueError(
                    "Management role must own the gateway tables, views and audit sequence"
                )
            return
        role = sql.Identifier(app_role)
        conn.execute(
            sql.SQL("""GRANT INSERT, UPDATE ON enterprise_users, enterprise_instances,
            enterprise_applications, enterprise_grants, mcp_calls, enterprise_queries TO {}""").format(
                role
            )
        )
        conn.execute(sql.SQL("GRANT INSERT,UPDATE ON enterprise_visibility TO {}").format(role))
        conn.execute(sql.SQL("GRANT UPDATE ON mcp_policy TO {}").format(role))
        conn.execute(sql.SQL("GRANT INSERT ON enterprise_originals TO {}").format(role))
        conn.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION {}.purge_enterprise_originals() TO {}").format(
                schema, role
            )
        )
        conn.execute(
            sql.SQL("REVOKE ALL ON {}.tenant_binding FROM PUBLIC, {}").format(schema, role)
        )
        relations = sql.SQL(", ").join(
            sql.Identifier(schema_name, name) for name in MANAGEMENT_RELATIONS
        )
        conn.execute(sql.SQL("GRANT SELECT ON {} TO {}").format(relations, role))
        conn.execute(
            sql.SQL("""
                GRANT INSERT, UPDATE ON administrators, execution_tokens, gateway_apps,
                  gateway_app_categories, feishu_subjects,
                  approvals, object_grants TO {}
            """).format(role)
        )
        conn.execute(sql.SQL("GRANT DELETE ON gateway_apps TO {}").format(role))
        conn.execute(sql.SQL("GRANT DELETE ON gateway_app_categories TO {}").format(role))
        conn.execute(
            sql.SQL(
                "GRANT INSERT, UPDATE (last_seen_at, checked_at, name, union_id) ON feishu_group_participants TO {}"
            ).format(role)
        )
        conn.execute(sql.SQL("GRANT INSERT ON feishu_user_mapping TO {}").format(role))
        conn.execute(
            sql.SQL("GRANT INSERT, UPDATE ON regex_grant_rules, regex_grant_requests TO {}").format(
                role
            )
        )
        conn.execute(
            sql.SQL("GRANT INSERT, UPDATE, DELETE ON regex_grant_sources TO {}").format(role)
        )
        # Reconcile the ACL even when all schema migrations were already applied.
        conn.execute(sql.SQL("REVOKE UPDATE ON TABLE {}.sql_requests FROM {}").format(schema, role))
        conn.execute(
            sql.SQL("""
                GRANT INSERT, UPDATE (status, error_code, row_count, column_count, truncated,
                                      elapsed_ms, finished_at)
                ON TABLE {}.sql_requests TO {}
            """).format(schema, role)
        )
        conn.execute(
            sql.SQL(
                "GRANT INSERT, UPDATE, DELETE ON admin_sessions, login_rate_limits TO {}"
            ).format(role)
        )
        conn.execute(sql.SQL("GRANT INSERT, DELETE ON catalog_objects TO {}").format(role))
        conn.execute(
            sql.SQL(
                "GRANT EXECUTE ON FUNCTION {}.register_catalog_object(text, text) TO {}"
            ).format(schema, role)
        )
        conn.execute(
            sql.SQL(
                "GRANT UPDATE (last_attempt_at, last_success_at, status, attempted_rules_revision) "
                "ON catalog_sync_state TO {}"
            ).format(role)
        )
        conn.execute(
            sql.SQL(
                "GRANT UPDATE (excluded_schemas, excluded_prefixes, revision, options) "
                "ON settings TO {}"
            ).format(role)
        )
        conn.execute(
            sql.SQL("GRANT INSERT (request_id, ciphertext) ON sql_request_originals TO {}").format(
                role
            )
        )
        conn.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION {}.purge_expired_sql_originals() TO {}").format(
                schema, role
            )
        )
        conn.execute(sql.SQL("GRANT INSERT ON audit_events TO {}").format(role))
        conn.execute(
            sql.SQL("GRANT USAGE, SELECT ON SEQUENCE {}.audit_events_id_seq TO {}").format(
                schema, role
            )
        )
