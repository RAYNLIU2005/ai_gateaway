"""Department-pilot acceptance over isolated PostgreSQL databases and OpenLDAP."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import secrets
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.request import OpenerDirector, Request
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.errors import (
    ForeignKeyViolation,
    InsufficientPrivilege,
    RaiseException,
    UniqueViolation,
)
from psycopg.types.json import Jsonb
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from gateway.approvals import oa_approvals
from gateway.config import FeishuOASettings, Settings
from gateway.db import management_engine, management_pool, migrate
from gateway.feishu.oa import FeishuError, FeishuOAClient
from gateway.main import create_app

ORIGIN = "http://127.0.0.1:5173"


@dataclass(frozen=True, repr=False)
class Environment:
    settings: Settings
    migration_dsn: str
    setup_env: dict[str, str]
    business_owner_dsn: str
    owner_username: str
    owner_password: str
    approver_username: str
    approver_password: str


@pytest.fixture(scope="module")
def database_env() -> Environment:
    if not os.environ.get("GATEWAY_TEST_MANAGEMENT_DSN"):
        pytest.skip("use python3 scripts/test-services.py to provision real test services")

    def setting(name: str) -> str:
        return os.environ[f"GATEWAY_TEST_{name}"]

    for key, database, role in (
        ("MANAGEMENT_DSN", "gw_management", "gw_management_app"),
        ("MIGRATION_DSN", "gw_management", "gw_migrator"),
        ("EXECUTION_DSN", "gw_business", "gw_reader"),
        ("BUSINESS_OWNER_DSN", "gw_business", "gw_business_owner"),
    ):
        connection = conninfo_to_dict(setting(key))
        assert (connection["host"], connection["dbname"], connection["user"]) == (
            "127.0.0.1",
            database,
            role,
        )

    # Do not pass unrelated local credentials or configuration into the child process.
    setup_env = {
        "GATEWAY_FEISHU_TENANT_KEY": "tenant_pilot",
        "GATEWAY_SQL_ORIGINAL_KEY": Fernet.generate_key().decode(),
        "GATEWAY_MANAGEMENT_DB_SCHEMA": "gateway",
        "GATEWAY_ADMIN_ORIGIN": ORIGIN,
        "GATEWAY_SECURE_COOKIE": "false",
        "GATEWAY_MAX_ROWS": "2",
        "GATEWAY_MAX_RESULT_BYTES": "1024",
        "GATEWAY_EXECUTION_TIMEOUT_MS": "1700",
        **{
            f"GATEWAY_{key}": setting(key)
            for key in (
                "LDAP_URI",
                "LDAP_CA_FILE",
                "LDAP_BASE_DN",
                "LDAP_BIND_DN",
                "LDAP_BIND_PASSWORD",
            )
        },
    }
    for role in ("MANAGEMENT", "EXECUTION"):
        dsn = setting(f"{role}_DSN")
        connection = conninfo_to_dict(dsn)
        for field, key in (
            ("HOST", "host"),
            ("PORT", "port"),
            ("NAME", "dbname"),
            ("USER", "user"),
            ("PASSWORD", "password"),
        ):
            value = connection[key]
            assert isinstance(value, str)
            setup_env[f"GATEWAY_{role}_DB_{field}"] = value
        setup_env[f"GATEWAY_{role}_DB_SSLMODE"] = "disable"  # Isolated loopback test PostgreSQL.
    with pytest.MonkeyPatch.context() as patch:
        for key in tuple(os.environ):
            if key.startswith("GATEWAY_"):
                patch.delenv(key)
        for key, value in setup_env.items():
            patch.setenv(key, value)
        settings = Settings.from_env()
    output = Environment(
        settings,
        setting("MIGRATION_DSN"),
        setup_env,
        setting("BUSINESS_OWNER_DSN"),
        setting("LDAP_OWNER_USERNAME"),
        setting("LDAP_OWNER_PASSWORD"),
        setting("LDAP_APPROVER_USERNAME"),
        setting("LDAP_APPROVER_PASSWORD"),
    )
    migrate(
        output.migration_dsn,
        expected_database="gw_management",
        app_role="gw_management_app",
        tenant_key=settings.feishu_tenant_key,
        schema_name=settings.management_schema,
    )
    return output


@pytest.fixture(scope="module")
def env(database_env: Environment) -> Environment:
    output = database_env
    owner_env = output.setup_env.copy()
    migration = conninfo_to_dict(output.migration_dsn)
    owner_env.update(
        GATEWAY_MANAGEMENT_DB_USER=str(migration["user"]),
        GATEWAY_MANAGEMENT_DB_PASSWORD=str(migration["password"]),
    )
    for args in (
        ("bootstrap-owner", output.owner_username),
        ("register-object", "pilot", "orders", "table"),
        ("register-object", "pilot", "order_summary", "view"),
    ):
        result = subprocess.run([sys.executable, "-m", "gateway.cli", *args], env=owner_env)
        if result.returncode != 0:
            pytest.fail(f"test setup command {args[0]} failed ({result.returncode})", pytrace=False)
    return output


@pytest.mark.integration
def test_gateway_rejects_management_database_bound_to_another_tenant(env: Environment) -> None:
    settings = replace(env.settings, feishu_tenant_key="different_tenant")
    with pytest.raises(RuntimeError, match="Management database tenant does not match"):
        with TestClient(create_app(settings)):
            pytest.fail("A gateway must not start with a different tenant")


@pytest.mark.integration
def test_default_migration_refuses_to_initialize_over_legacy_schema(env: Environment) -> None:
    with pytest.raises(ValueError, match="GATEWAY_MANAGEMENT_DB_SCHEMA=gateway"):
        migrate(
            env.migration_dsn,
            expected_database="gw_management",
            app_role="gw_management_app",
            tenant_key=env.settings.feishu_tenant_key,
        )
    with psycopg.connect(env.migration_dsn) as owner:
        assert owner.execute("SELECT to_regclass('public.schema_migrations')").fetchone() == (None,)


@pytest.mark.integration
def test_migration_cannot_rebind_management_database(env: Environment) -> None:
    with pytest.raises(ValueError, match="Management database tenant does not match"):
        migrate(
            env.migration_dsn,
            expected_database="gw_management",
            app_role="gw_management_app",
            tenant_key="different_tenant",
            schema_name="gateway",
        )
    with psycopg.connect(env.settings.management_dsn) as app:
        assert app.execute("SELECT tenant_key FROM gateway.tenant_binding").fetchone() == (
            env.settings.feishu_tenant_key,
        )
        with pytest.raises(InsufficientPrivilege), app.transaction():
            app.execute("UPDATE gateway.tenant_binding SET tenant_key = 'different_tenant'")


@pytest.mark.integration
def test_single_tenant_grant_migration_preserves_history_and_rejects_mixed_tenants(
    env: Environment,
) -> None:
    migration = (
        Path(__file__).resolve().parents[1] / "migrations" / "018_single_tenant_object_grants.sql"
    ).read_text()
    tenant = env.settings.feishu_tenant_key
    with psycopg.connect(env.migration_dsn) as conn:
        conn.execute("SET LOCAL search_path = gateway, pg_catalog")
        conn.execute("SELECT set_config('gateway.migration_tenant_key', %s, true)", (tenant,))
        # Reconstruct the pre-migration grant shape in a rollback-only transaction.
        conn.execute("DROP TABLE tenant_binding")
        conn.execute("DROP INDEX one_active_object_grant")
        conn.execute("ALTER TABLE object_grants ADD COLUMN app_id text")
        conn.execute("UPDATE object_grants SET app_id='legacy_app'")
        conn.execute("ALTER TABLE object_grants ALTER COLUMN app_id SET NOT NULL")
        conn.execute("ALTER TABLE object_grants ADD COLUMN tenant_key text")
        conn.execute("UPDATE object_grants SET tenant_key=%s", (tenant,))
        conn.execute("ALTER TABLE object_grants ALTER COLUMN tenant_key SET NOT NULL")
        conn.execute("""
            CREATE UNIQUE INDEX one_active_object_grant ON object_grants
            (subject_type, app_id, tenant_key, subject_id, schema, object_name)
            WHERE revoked_at IS NULL
        """)
        conn.execute("INSERT INTO feishu_subjects VALUES ('person', 'single-tenant', 'Fixture')")
        insert = """
            INSERT INTO object_grants
              (id, subject_type, app_id, tenant_key, subject_id, schema, object_name, revoked_at)
            VALUES (%s, 'person', 'app', %s, 'single-tenant', 'pilot', 'orders', %s)
        """
        conn.execute(insert, ("active", tenant, None))
        conn.execute(insert, ("history", tenant, "2025-01-01Z"))
        for revoked_at in (None, "2025-01-01Z"):
            conn.execute(insert, ("foreign", "different_tenant", revoked_at))
            with (
                pytest.raises(RaiseException, match="outside the configured tenant"),
                conn.transaction(),
            ):
                conn.execute(migration)
            assert conn.execute(
                "SELECT tenant_key FROM object_grants WHERE id='foreign'"
            ).fetchone() == ("different_tenant",)
            conn.execute("DELETE FROM object_grants WHERE id='foreign'")
        conn.execute(migration)
        assert conn.execute("""
            SELECT id, revoked_at IS NULL FROM object_grants
            WHERE subject_id='single-tenant' ORDER BY id
        """).fetchall() == [("active", True), ("history", False)]
        assert not conn.execute("""
            SELECT 1 FROM information_schema.columns
            WHERE table_schema='gateway' AND table_name='object_grants' AND column_name='tenant_key'
        """).fetchone()
        with pytest.raises(UniqueViolation), conn.transaction():
            conn.execute("""
                INSERT INTO object_grants (id, subject_type, app_id, subject_id, schema, object_name)
                VALUES ('duplicate', 'person', 'app', 'single-tenant', 'pilot', 'orders')
            """)
        conn.rollback()


@pytest.mark.integration
def test_execution_tokens_schema_uses_management_database_binding(env: Environment) -> None:
    with psycopg.connect(env.settings.management_dsn) as conn:
        assert not conn.execute("""
            SELECT 1 FROM information_schema.columns
            WHERE table_schema='gateway' AND table_name='execution_tokens' AND column_name='tenant_key'
        """).fetchone()


@pytest.mark.integration
def test_execution_token_migration_preserves_same_tenant_and_rejects_foreign_history(
    env: Environment,
) -> None:
    migration = (
        Path(__file__).resolve().parents[1] / "migrations/020_single_tenant_execution_tokens.sql"
    ).read_text()
    tenant = env.settings.feishu_tenant_key
    with psycopg.connect(env.migration_dsn) as conn, conn.transaction(force_rollback=True):
        conn.execute("SET LOCAL search_path = gateway, pg_catalog")
        conn.execute("ALTER TABLE execution_tokens ADD COLUMN tenant_key text")
        conn.execute("UPDATE execution_tokens SET tenant_key = %s", (tenant,))
        conn.execute("ALTER TABLE execution_tokens ALTER COLUMN tenant_key SET NOT NULL")
        insert = """
            INSERT INTO execution_tokens
              (id, token_hash, name, app_id, tenant_key, created_by, expires_at, revoked_at)
            SELECT %s, %s, 'Fixture', 'app', %s, id, %s, %s FROM administrators
            ORDER BY id LIMIT 1
        """
        conn.execute(insert, ("active-token", "hash-active", tenant, "2030-01-01Z", None))
        conn.execute(
            insert, ("revoked-token", "hash-revoked", tenant, "2030-01-01Z", "2025-01-01Z")
        )
        conn.execute(insert, ("expired-token", "hash-expired", tenant, "2025-01-01Z", None))
        for expires_at, revoked_at in (
            ("2030-01-01Z", None),
            ("2030-01-01Z", "2025-01-01Z"),
            ("2025-01-01Z", None),
        ):
            conn.execute(
                insert, ("foreign-token", "hash-foreign", "outside", expires_at, revoked_at)
            )
            with (
                pytest.raises(RaiseException, match="outside the bound tenant"),
                conn.transaction(),
            ):
                conn.execute(migration)
            assert conn.execute(
                "SELECT tenant_key FROM execution_tokens WHERE id = 'foreign-token'"
            ).fetchone() == ("outside",)
            conn.execute("DELETE FROM execution_tokens WHERE id = 'foreign-token'")
        snapshot = """
            SELECT id, token_hash, app_id, expires_at, revoked_at, created_at, updated_at
            FROM execution_tokens WHERE token_hash LIKE 'hash-%' ORDER BY id
        """
        before = conn.execute(snapshot).fetchall()
        assert len(before) == 3
        conn.execute(migration)
        assert conn.execute(snapshot).fetchall() == before


@pytest.mark.integration
def test_orm_returns_clean_connection_to_shared_management_pool(env: Environment) -> None:
    settings = replace(env.settings, management_pool_size=1)
    with management_pool(settings) as pool:
        with pool.connection() as conn:
            before = conn.execute("SELECT pg_backend_pid() AS pid").fetchone()
            assert before is not None
        engine = management_engine(pool)
        try:
            with Session(engine) as session:
                session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
                assert session.scalar(text("SELECT pg_backend_pid()")) == before["pid"]
            with pool.connection() as conn:
                after = conn.execute(
                    "SELECT pg_backend_pid() AS pid, current_setting('transaction_read_only') AS ro"
                ).fetchone()
                assert after == {"pid": before["pid"], "ro": "off"}
        finally:
            engine.dispose()


@pytest.mark.integration
def test_orm_disconnect_releases_shared_management_pool_slot(env: Environment) -> None:
    settings = replace(env.settings, management_pool_size=1)
    with management_pool(settings) as pool:
        engine = management_engine(pool)
        try:
            with Session(engine) as session:
                pid = session.scalar(text("SELECT pg_backend_pid()"))
                with psycopg.connect(settings.management_dsn, autocommit=True) as other:
                    assert other.execute(
                        "SELECT pg_terminate_backend(%s, 1000)", (pid,)
                    ).fetchone() == (True,)
                with pytest.raises(DBAPIError) as error:
                    session.execute(text("SELECT 1"))
                assert error.value.connection_invalidated
            with pool.connection() as conn:
                replacement = conn.execute("SELECT pg_backend_pid() AS pid").fetchone()
                assert replacement is not None and replacement["pid"] != pid
        finally:
            engine.dispose()


@pytest.mark.integration
def test_orm_checkout_does_not_log_postgres_notices(
    env: Environment, caplog: pytest.LogCaptureFixture
) -> None:
    settings = replace(env.settings, management_pool_size=1)
    with management_pool(settings) as pool:
        engine = management_engine(pool)
        try:
            with caplog.at_level(logging.INFO, logger="sqlalchemy.dialects.postgresql"):
                with Session(engine) as session:
                    session.execute(text("DO $$ BEGIN RAISE NOTICE 'test notice'; END $$"))
                with pool.connection() as conn:
                    conn.execute("DO $$ BEGIN RAISE NOTICE 'test notice'; END $$")
            assert "test notice" not in caplog.text
        finally:
            engine.dispose()


@pytest.mark.integration
def test_postgres_roles_cannot_cross_boundary(env: Environment) -> None:
    reader_into_management = make_conninfo(env.settings.execution_dsn, dbname="gw_management")
    management_into_business = make_conninfo(env.settings.management_dsn, dbname="gw_business")
    for dsn in (reader_into_management, management_into_business):
        with pytest.raises(psycopg.OperationalError):
            psycopg.connect(dsn)
    with psycopg.connect(env.settings.execution_dsn, autocommit=True) as reader:
        assert reader.execute("SELECT id FROM pilot.orders LIMIT 1").fetchone() is not None
        with pytest.raises(InsufficientPrivilege):
            reader.execute("UPDATE pilot.orders SET label = 'not permitted'")
        with pytest.raises(InsufficientPrivilege):
            reader.execute("CREATE TEMP TABLE not_allowed (id int)")
    with psycopg.connect(env.settings.management_dsn, autocommit=True) as management:
        with pytest.raises(InsufficientPrivilege):
            management.execute("DELETE FROM gateway.audit_events")
        with pytest.raises(InsufficientPrivilege):
            management.execute(
                "INSERT INTO gateway.approved_objects VALUES ('bad', 'name', 'table')"
            )
        for operation in (
            "UPDATE gateway.approved_objects SET kind = 'view'",
            "DELETE FROM gateway.approved_objects",
        ):
            with pytest.raises(InsufficientPrivilege):
                management.execute(operation)
        assert management.execute(
            "SELECT gateway.register_catalog_object('bad', 'name')"
        ).fetchone() == (None,)


@pytest.mark.integration
def test_feishu_subject_migration_preserves_exact_scope(env: Environment) -> None:
    migrations = Path(__file__).resolve().parents[1] / "migrations"
    with psycopg.connect(env.migration_dsn) as conn:
        conn.execute("CREATE SCHEMA legacy_subject_test")
        conn.execute("SET LOCAL search_path = legacy_subject_test, pg_catalog")
        conn.execute((migrations / "001_management.sql").read_text())
        conn.execute(
            "INSERT INTO administrators VALUES ('owner', 'directory', 'entry', 'owner', 'owner')"
        )
        conn.execute("""
            INSERT INTO chat_groups VALUES
            ('a', 'app', 'enabled', 'shared', 'A group', true),
            ('b', 'app', 'disabled', 'shared', 'B group', false)
            """)
        conn.execute("""
            INSERT INTO approvals (id, subject_type, app_id, tenant_key, subject_id, objects, reason, requested_by)
            VALUES ('a', 'group', 'app', 'enabled', 'shared', '[]', 'fixture', 'owner'),
                   ('b', 'group', 'app', 'disabled', 'shared', '[]', 'fixture', 'owner'),
                   ('c', 'person', 'app', 'enabled', 'shared', '[]', 'fixture', 'owner'),
                   ('d', 'group', 'app', 'missing', 'shared', '[]', 'fixture', 'owner')
            """)
        conn.execute("""
            INSERT INTO object_grants (id, subject_type, app_id, tenant_key, subject_id, schema, object_name, approval_id)
            SELECT id, subject_type, app_id, tenant_key, subject_id, 'pilot', 'orders', id FROM approvals
            """)
        conn.execute((migrations / "010_feishu_subjects.sql").read_text())
        assert conn.execute("SELECT * FROM feishu_subjects ORDER BY subject_type").fetchall() == [
            ("group", "shared", "A group"),
            ("person", "shared", "shared"),
        ]
        assert conn.execute(
            "SELECT id, revoked_at IS NULL FROM object_grants ORDER BY id"
        ).fetchall() == [
            ("a", True),
            ("b", False),
            ("c", True),
            ("d", False),
        ]
        assert conn.execute("SELECT resource FROM audit_events ORDER BY resource").fetchall() == [
            ("b",),
            ("d",),
        ]
        for table in ("approvals", "object_grants"):
            with pytest.raises(ForeignKeyViolation), conn.transaction():
                conn.execute(
                    psycopg.sql.SQL("UPDATE {} SET subject_id = 'unknown' WHERE id = 'a'").format(
                        psycopg.sql.Identifier(table)
                    )
                )
        conn.rollback()


@pytest.mark.integration
def test_registry_removal_revokes_grants_and_keeps_history(env: Environment) -> None:
    with psycopg.connect(env.migration_dsn) as conn:
        conn.execute("SET LOCAL search_path = gateway, pg_catalog")
        conn.execute("""
            INSERT INTO feishu_subjects VALUES
              ('group', 'registry-removal', 'Fixture group'),
              ('person', 'registry-removal', 'Fixture person')
            """)
        conn.execute("""
            INSERT INTO approved_objects VALUES
              ('registry_fixture', 'removed', 'table'), ('registry_fixture', 'kept', 'view')
            """)
        conn.execute("""
            INSERT INTO object_grants
              (id, subject_type, subject_id, schema, object_name, revoked_at)
            VALUES
              ('registry-group', 'group', 'registry-removal', 'registry_fixture', 'removed', NULL),
              ('registry-person', 'person', 'registry-removal', 'registry_fixture', 'removed', NULL),
              ('registry-kept', 'person', 'registry-removal', 'registry_fixture', 'kept', NULL),
              ('registry-history', 'group', 'registry-removal', 'registry_fixture', 'removed', '2025-01-01Z')
            """)
        remove = (
            "DELETE FROM approved_objects WHERE schema='registry_fixture' AND object_name='removed'"
        )
        status = """
            SELECT id, revoked_at IS NULL FROM object_grants
            WHERE schema = 'registry_fixture' ORDER BY id
            """
        with conn.transaction() as savepoint:
            conn.execute(remove)
            assert conn.execute(status).fetchall() == [
                ("registry-group", False),
                ("registry-history", False),
                ("registry-kept", True),
                ("registry-person", False),
            ]
            assert conn.execute("""
                SELECT resource, details->>'reason', details->>'tenant_key' FROM audit_events
                WHERE action = 'grant.revoked' AND resource LIKE 'registry-%' ORDER BY resource
                """).fetchall() == [
                ("registry-group", "object_unregistered", env.settings.feishu_tenant_key),
                ("registry-person", "object_unregistered", env.settings.feishu_tenant_key),
            ]
            raise psycopg.Rollback(savepoint)
        assert conn.execute(status).fetchall()[0] == ("registry-group", True)
        assert conn.execute("""
            SELECT count(*) FROM audit_events WHERE resource LIKE 'registry-%'
            """).fetchone() == (0,)
        conn.execute(remove)
        with pytest.raises(ForeignKeyViolation), conn.transaction():
            conn.execute("UPDATE object_grants SET revoked_at=NULL WHERE id='registry-group'")
        conn.execute("INSERT INTO approved_objects VALUES ('registry_fixture', 'removed', 'table')")
        assert conn.execute(status).fetchall() == [
            ("registry-group", False),
            ("registry-history", False),
            ("registry-kept", True),
            ("registry-person", False),
        ]
        conn.execute("""
            INSERT INTO object_grants
              (id, subject_type, subject_id, schema, object_name)
            VALUES ('registry-new', 'group', 'registry-removal', 'registry_fixture', 'removed')
            """)
        assert ("registry-new", True) in conn.execute(status).fetchall()
        conn.rollback()


@pytest.mark.integration
def test_registry_removal_migration_revokes_existing_orphans(env: Environment) -> None:
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "013_revoke_unregistered_object_grants.sql"
    )
    with psycopg.connect(env.migration_dsn) as conn:
        conn.execute("SET LOCAL search_path = gateway, pg_catalog")
        # Reconstruct the previous schema transactionally, without changing other fixtures.
        conn.execute("DROP TRIGGER revoke_grants_before_object_removal ON approved_objects")
        conn.execute("DROP FUNCTION revoke_grants_on_object_removal()")
        conn.execute("ALTER TABLE object_grants DROP COLUMN active_object_schema")
        conn.execute(
            "ALTER TABLE object_grants ADD COLUMN tenant_key text NOT NULL DEFAULT 'tenant'"
        )
        conn.execute("ALTER TABLE object_grants ADD COLUMN app_id text")
        conn.execute("UPDATE object_grants SET app_id='legacy_app'")
        conn.execute("ALTER TABLE object_grants ALTER COLUMN app_id SET NOT NULL")
        conn.execute("INSERT INTO feishu_subjects VALUES ('person', 'legacy-registry', 'Fixture')")
        conn.execute("""
            INSERT INTO object_grants
              (id, subject_type, app_id, tenant_key, subject_id, schema, object_name, revoked_at)
            VALUES
              ('legacy-missing', 'person', 'app', 'tenant', 'legacy-registry', 'legacy_fixture', 'missing', NULL),
              ('legacy-history', 'person', 'app', 'tenant', 'legacy-registry', 'legacy_fixture', 'missing', '2025-01-01Z'),
              ('legacy-kept', 'person', 'app', 'tenant', 'legacy-registry', 'pilot', 'orders', NULL)
            """)
        conn.execute(migration.read_text())
        assert conn.execute("""
            SELECT id, revoked_at IS NULL, revoked_at = '2025-01-01Z'
            FROM object_grants WHERE subject_id = 'legacy-registry' ORDER BY id
            """).fetchall() == [
            ("legacy-history", False, True),
            ("legacy-kept", True, None),
            ("legacy-missing", False, False),
        ]
        assert conn.execute("""
            SELECT actor, resource, details->>'reason' FROM audit_events
            WHERE action = 'grant.revoked' AND resource LIKE 'legacy-%'
            """).fetchall() == [("system:migration", "legacy-missing", "object_unregistered")]
        conn.rollback()


class Pilot:
    def __init__(self, client: TestClient, env: Environment) -> None:
        self.cli = client
        self.env = env
        self.cookie = "admin_session"
        self.owner_csrf: str = ""
        self.approver_csrf: str = ""
        self.owner_cookie: str = ""
        self.approver_cookie: str = ""
        self.agent_token: str = ""

    @contextmanager
    def as_role(self, who: str) -> Iterator[dict[str, str]]:
        token, csrf = (
            (self.owner_cookie, self.owner_csrf)
            if who == "owner"
            else (self.approver_cookie, self.approver_csrf)
        )
        yield {"Origin": ORIGIN, "Cookie": f"{self.cookie}={token}", "X-CSRF-Token": csrf}

    def login(self, username: str, password: str) -> tuple[dict[str, Any], str]:
        # Independent browsers: a new login in the same browser rotates its session.
        self.cli.cookies.clear()
        resp = self.cli.post(
            "/api/admin/auth/login",
            headers={"Origin": ORIGIN},
            json={"username": username, "password": password},
        )
        assert resp.status_code == 200, resp.text
        assert "httponly" in resp.headers["set-cookie"].lower()
        cookie = resp.cookies.get(self.cookie)
        assert cookie is not None
        return resp.json(), cookie

    def post(self, path: str, payload: dict[str, Any], who: str = "owner", status: int = 201):
        with self.as_role(who) as headers:
            resp = self.cli.post(f"/api/admin/{path}", headers=headers, json=payload)
        assert resp.status_code == status, resp.text
        return resp

    def delete(self, path: str, who: str = "owner") -> None:
        with self.as_role(who) as headers:
            resp = self.cli.delete(f"/api/admin/{path}", headers=headers)
        assert resp.status_code == 204, resp.text

    def get(self, path: str):
        with self.as_role("owner") as headers:
            resp = self.cli.get(f"/api/admin/{path}", headers=headers)
        assert resp.status_code == 200, resp.text
        return resp.json()

    def execute(
        self,
        sql: str = "SELECT id FROM pilot.orders ORDER BY id",
        *,
        context: dict[str, Any] | None = None,
        extra_fields: dict[str, Any] | None = None,
        parameters: list[Any] | None = None,
        token: str | None = None,
        expected: int = 200,
        code: str | None = None,
    ):
        auth = self.agent_token if token is None else token
        payload = {
            "sql": sql,
            "parameters": parameters or [],
            **(extra_fields or {}),
            "feishu_context": {
                "chat_id": "oc_pilot_group",
                "sender_open_id": "ou_no_person_grant",
                "app_id": "cli_pilot",
                "chat_type": "group",
                "message_id": "om_fixture",
                **(context or {}),
            },
        }
        resp = self.cli.post(
            "/api/sql-executions", json=payload, headers={"Authorization": f"Bearer {auth}"}
        )
        assert resp.status_code == expected, resp.text
        if code:
            assert resp.json()["error"]["code"] == code, resp.text
            assert resp.headers["x-request-id"] == resp.json()["error"]["request_id"]
        return resp

    def legacy_application(
        self,
        kind: str,
        sub: str,
        objects: list[str],
        *,
        requested_by: str,
        app_id: str = "cli_pilot",
        tenant_key: str = "tenant_pilot",
    ) -> dict[str, Any]:
        # Pre-upgrade manual applications still exercise the real decision and grant APIs.
        entry_id = uuid4().hex
        with psycopg.connect(self.env.settings.management_dsn) as conn:
            conn.execute(
                """INSERT INTO gateway.approvals
                (id, subject_type, app_id, tenant_key, subject_id, objects, reason, requested_by)
                VALUES (%s, %s, %s, %s, %s, %s, 'department pilot', %s)""",
                (
                    entry_id,
                    kind,
                    app_id,
                    tenant_key,
                    sub,
                    Jsonb([{"schema": "pilot", "object_name": obj} for obj in objects]),
                    requested_by,
                ),
            )
        return self.get(f"approvals/{entry_id}")


TABLE_METADATA = """
SELECT table_schema, table_name
FROM information_schema.tables
WHERE table_type = 'BASE TABLE'
  AND table_schema NOT IN ('pg_catalog', 'information_schema')
ORDER BY table_schema, table_name;
"""
ALL_TABLE_METADATA = (
    "SELECT table_name, table_type FROM information_schema.tables ORDER BY table_name"
)
COLUMN_METADATA = """
SELECT c.column_name, c.ordinal_position, c.data_type, c.is_nullable
FROM information_schema.tables AS t
JOIN information_schema.columns AS c USING (table_schema, table_name)
WHERE t.table_schema = $1 AND t.table_name = $2
ORDER BY c.ordinal_position
"""


@pytest.mark.integration
def test_department_pilot(env: Environment, caplog: pytest.LogCaptureFixture) -> None:
    with TestClient(create_app(env.settings), base_url="http://127.0.0.1:8000") as client:
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        assert owner["role"] == "owner"
        assert client.get("/readyz").json() == {"ok": True}
        api = client.get("/openapi.json").json()
        assert {"AgentExecutionToken": []} in api["paths"]["/api/sql-executions"]["post"][
            "security"
        ]
        assert api["components"]["securitySchemes"]["AgentExecutionToken"]["scheme"] == "bearer"

        pilot.post(
            "execution-tokens",
            {
                "name": "wrong-field",
                "app_id": "cli_pilot",
                "expires_in_days": "1",
            },
            status=422,
        )
        resp = client.post(
            "/api/admin/execution-tokens",
            headers={"Origin": ORIGIN},
            json={
                "name": "agent",
                "app_id": "cli_pilot",
                "expires_in_days": 1,
            },
        )
        assert resp.status_code == 403 and resp.json()["error"]["code"] == "invalid_csrf_token"
        resp = client.patch(
            f"/api/admin/administrators/{owner['id']}",
            headers={
                "Cookie": f"{pilot.cookie}={pilot.owner_cookie}",
                "Origin": ORIGIN,
                "X-CSRF-Token": pilot.owner_csrf,
            },
            json={"enabled": False},
        )
        assert resp.status_code == 409 and resp.json()["error"]["code"] == "last_owner"
        approver_record = pilot.post(
            "administrators", {"username": env.approver_username, "role": "approver"}
        ).json()
        approver, pilot.approver_cookie = pilot.login(env.approver_username, env.approver_password)
        pilot.approver_csrf = approver["csrf_token"]
        assert approver_record["id"] == approver["id"]
        with pilot.as_role("approver") as headers:
            filtered_admins = client.get(
                f"/api/admin/administrators?record_id={owner['id']}", headers=headers
            ).json()
            assert filtered_admins["total"] == 1
            assert filtered_admins["items"][0]["username"] == owner["username"]
            logins = client.get("/api/admin/audit-events", headers=headers).json()["items"]
            login = next(
                row
                for row in logins
                if row["action"] == "admin.login" and row["actor"] == owner["id"]
            )
            assert login["actor_type"] == "administrator"
            assert login["actor_id"] == owner["id"] and login["actor_name"] == owner["username"]
        assert pilot.get(f"administrators?record_id={'0' * 32}")["total"] == 0
        assert client.get("/api/admin/administrators?record_id=invalid").status_code == 422

        token = pilot.post(
            "execution-tokens",
            {
                "name": "department-agent",
                "app_id": "cli_pilot",
                "expires_in_days": 1,
            },
        ).json()
        pilot.agent_token = token["token"]
        token_page = pilot.get("execution-tokens")
        assert token["id"] == token_page["items"][0]["id"]
        assert "tenant_key" not in token and "tenant_key" not in token_page["items"][0]
        assert "token" not in token_page["items"][0] and pilot.agent_token not in str(token_page)
        filtered_tokens = pilot.get(f"execution-tokens?record_id={token['id']}")
        assert filtered_tokens["total"] == 1 and filtered_tokens["items"] == token_page["items"][:1]
        group = {"subject_type": "group", "subject_id": "oc_pilot_group", "name": "Pilot group"}
        created_group = pilot.post("feishu-subjects", group).json()
        assert {key: created_group[key] for key in group} == group
        assert created_group["updated_at"] is not None
        pilot.post("feishu-subjects", group, status=409)
        assert pilot.get("feishu-subjects?subject_type=person")["items"] == []
        with pilot.as_role("approver") as headers:
            assert (
                client.post("/api/admin/feishu-subjects", headers=headers, json=group).status_code
                == 403
            )
        with pilot.as_role("owner") as headers:
            renamed = client.patch(
                "/api/admin/feishu-subjects/group/oc_pilot_group",
                headers=headers,
                json={"name": "Pilot group renamed"},
            )
            assert renamed.json() == {
                **created_group,
                "name": "Pilot group renamed",
                "updated_at": renamed.json()["updated_at"],
            }
            assert renamed.json()["updated_at"] > created_group["updated_at"]
        pilot.execute(token="not a credential", expected=401, code="invalid_execution_token")
        pilot.execute(
            context={"app_id": "outside"},
            expected=403,
            code="source_scope_mismatch",
        )
        pilot.execute(expected=403, code="object_not_granted")
        pilot.execute(TABLE_METADATA, token="invalid", expected=401, code="invalid_execution_token")
        pilot.execute(
            TABLE_METADATA,
            context={"app_id": "outside"},
            expected=403,
            code="source_scope_mismatch",
        )

        pending = pilot.legacy_application(
            "group", "oc_pilot_group", ["orders", "order_summary"], requested_by=owner["id"]
        )
        assert pending["status"] == "pending"
        summary = pilot.get("approvals")["items"][0]
        assert "reason" not in summary
        assert summary["subject_name"] == "Pilot group renamed"
        assert summary["requested_by"] == owner["id"]
        assert summary["requested_by_name"] == env.owner_username
        assert pending["reason"] == "department pilot"
        assert pending["subject_name"] == "Pilot group renamed"
        assert pending["requested_by_name"] == env.owner_username
        pilot.execute(expected=403, code="object_not_granted")
        pilot.post(
            f"approvals/{pending['id']}/decisions",
            {"decision": "approved", "reason": "self"},
            status=403,
        )
        with psycopg.connect(env.business_owner_dsn) as business:
            count = business.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE usename='gw_reader' "
                "AND application_name <> 'gateway-catalog'"
            ).fetchone()
            assert count == (0,), "a denied query should not even open the execution pool"
        assert (
            pilot.execute(TABLE_METADATA).json()["rows"] == []
        )  # Registration and pending grants are not enough.

        decision = {"decision": "approved", "reason": "reviewed pilot tables"}
        route = f"/api/admin/approvals/{pending['id']}/decisions"
        with psycopg.connect(env.migration_dsn, autocommit=True) as management:
            management.execute(
                "ALTER TABLE gateway.audit_events ADD CONSTRAINT test_approval_audit_unavailable "
                "CHECK (action <> 'approval.approved') NOT VALID"
            )
            try:
                failed = pilot.post(
                    f"approvals/{pending['id']}/decisions", decision, who="approver", status=503
                )
                assert failed.json()["error"]["code"] == "management_unavailable"
                assert pilot.get(f"approvals/{pending['id']}")["status"] == "pending"
                assert pilot.get("permissions")["items"] == []
            finally:
                management.execute(
                    "ALTER TABLE gateway.audit_events DROP CONSTRAINT test_approval_audit_unavailable"
                )

        with pilot.as_role("approver") as headers, ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = tuple(
                pool.map(lambda _: client.post(route, headers=headers, json=decision), range(2))
            )
        assert sorted(response.status_code for response in outcomes) == [201, 409]
        grants = pilot.get("permissions")["items"]
        assert len(grants) == 2 and all(row["updated_at"] for row in grants)
        assert {row["subject_name"] for row in grants} == {"Pilot group renamed"}
        with psycopg.connect(env.settings.management_dsn) as conn:
            grant_id = grants[0]["id"]
            stamp = conn.execute(
                "SELECT updated_at FROM gateway.object_grants WHERE id=%s", (grant_id,)
            ).fetchone()
            assert (
                conn.execute(
                    "UPDATE gateway.object_grants SET updated_at=NULL WHERE id=%s RETURNING updated_at",
                    (grant_id,),
                ).fetchone()
                == stamp
            )
        metadata = pilot.execute(TABLE_METADATA).json()
        assert metadata["columns"] == ["table_schema", "table_name"]
        assert metadata["rows"] == [["pilot", "orders"]] and not metadata["truncated"]
        metadata_audits = pilot.get(f"audit-events?request_id={metadata['request_id']}")["items"]
        admission_event = next(
            event for event in metadata_audits if event["action"] == "sql.admitted"
        )
        metadata_details = pilot.get(f"audit-events/{admission_event['id']}")["details"]
        assert metadata_details["metadata_views"] == ["tables"]
        assert pilot.execute(ALL_TABLE_METADATA).json()["rows"] == [
            ["order_summary", "VIEW"],
            ["orders", "BASE TABLE"],
        ]
        assert pilot.execute(COLUMN_METADATA, parameters=["pilot", "orders"]).json()["rows"] == [
            ["id", 1, "integer", "NO"],
            ["label", 2, "text", "NO"],
        ]
        assert pilot.execute(COLUMN_METADATA, parameters=["pilot", "denied"]).json()["rows"] == []
        pilot.execute(
            "SELECT * FROM information_schema.views", expected=422, code="unsupported_sql"
        )
        unsupported = "SELECT * FROM pg_catalog.pg_class"
        denied = pilot.execute(unsupported, expected=422, code="unsupported_sql")
        denied_rid = denied.headers["x-request-id"]
        filtered_denied = pilot.get(
            "sql-requests?app_id=cli_pilot&chat_type=group&error_code=unsupported_sql&limit=100"
        )
        assert filtered_denied["total"] >= 1
        assert any(row["request_id"] == denied_rid for row in filtered_denied["items"])
        assert pilot.get(f"sql-requests/{denied_rid}/sql")["sql"] == unsupported
        denied_detail = pilot.get(f"sql-requests/{denied_rid}")
        assert denied_detail["column_count"] is None and denied_detail["truncated"] is None
        untrusted = pilot.execute(
            unsupported, token="invalid", expected=401, code="invalid_execution_token"
        )
        with pilot.as_role("owner") as headers:
            untrusted_rid = untrusted.headers["x-request-id"]
            assert (
                client.get(
                    f"/api/admin/sql-requests/{untrusted_rid}/sql", headers=headers
                ).status_code
                == 404
            )
        pilot.execute(
            "SELECT t.table_name FROM information_schema.tables t, pilot.denied d",
            expected=403,
            code="object_not_granted",
        )
        duplicate = pilot.legacy_application(
            "group", "oc_pilot_group", ["orders", "order_summary"], requested_by=owner["id"]
        )
        pilot.post(f"approvals/{duplicate['id']}/decisions", decision, who="approver")
        assert pilot.get("permissions")["items"] == grants

        def catalog_usage() -> dict[str, int]:
            return {
                row["object_name"]: row["usage_count"]
                for row in pilot.get("object-catalog?schema=pilot")["items"]
            }

        assert catalog_usage()["orders"] == catalog_usage()["order_summary"] == 0
        query = (
            "SELECT a.id FROM pilot.orders a JOIN pilot.orders b ON a.id = b.id "
            "JOIN pilot.order_summary v ON a.id = v.id"
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            successes = list(pool.map(lambda _: pilot.execute(query), range(2)))
        pilot.execute("SELECT missing FROM pilot.orders", expected=422, code="query_failed")
        pilot.execute("SELECT id FROM pilot.denied", expected=403, code="object_not_granted")
        with psycopg.connect(env.settings.management_dsn) as management:
            management.execute(
                "UPDATE gateway.sql_requests SET status='succeeded' WHERE request_id=%s",
                (successes[0].headers["x-request-id"],),
            )
        assert catalog_usage()["orders"] == catalog_usage()["order_summary"] == 2

        # Replay the migration against real historical requests, then roll it back.
        migration = Path(__file__).resolve().parents[1] / "migrations/019_object_usage_counts.sql"
        with psycopg.connect(env.migration_dsn) as management:
            with management.transaction(force_rollback=True):
                management.execute("""
                    DROP TRIGGER count_successful_object_usage ON gateway.sql_requests;
                    DROP FUNCTION gateway.count_successful_object_usage();
                    DROP TABLE gateway.object_usage_counts;
                    """)
                management.execute(migration.read_text(encoding="utf-8"))
                assert management.execute("""
                    SELECT object_name, usage_count FROM gateway.object_usage_counts
                    WHERE schema='pilot' ORDER BY object_name
                    """).fetchall() == [("order_summary", 2), ("orders", 2)]

        assert pilot.execute(
            "SELECT table_name, kind FROM information_schema.warehouse_tables ORDER BY table_name"
        ).json()["rows"] == [["order_summary", "view"], ["orders", "table"]]
        inspection = (
            "SELECT column_name, not_null FROM information_schema.warehouse_columns "
            "WHERE table_name = $1 ORDER BY ordinal_position"
        )
        assert pilot.execute(inspection, parameters=["orders"]).json()["rows"] == [
            ["id", True],
            ["label", True],
        ]
        assert pilot.execute(inspection, parameters=["denied"]).json()["rows"] == []
        assert pilot.execute(
            "SELECT transaction_read_only FROM information_schema.warehouse_connection"
        ).json()["rows"] == [[True]]
        sample = (
            "SELECT pg_catalog.left(label::pg_catalog.text, 513) FROM pilot.orders WHERE id = 1"
        )
        assert pilot.execute(sample).json()["rows"] == [["alpha"]]
        pilot.execute(
            sample.replace("pilot.orders", "pilot.denied"), expected=403, code="object_not_granted"
        )

        original = "-- synthetic audit fixture\nSELECT id,label FROM pilot.orders WHERE id >= $1 ORDER BY id  "
        response = pilot.execute(original, parameters=[1])
        result = response.json()
        assert (
            result["columns"] == ["id", "label"]
            and result["row_count"] == 2
            and result["truncated"]
        )
        assert [row[0] for row in result["rows"]] == [1, 2]
        rid = response.headers["x-request-id"]
        detail = pilot.get(f"sql-requests/{rid}")
        assert detail["status"] == "succeeded" and len(detail["grant_ids"]) == 1
        assert "sql" not in detail and "parameters" not in detail
        assert detail["row_count"] == 2 and detail["column_count"] == 2
        assert detail["truncated"] is True and "rows" not in detail
        summaries = pilot.get(f"sql-requests?request_id={rid}")["items"]
        assert len(summaries) == 1 and "sender_open_id" not in summaries[0]
        assert summaries[0]["app_id"] == "cli_pilot"
        assert summaries[0]["app_name"] is None
        assert "sql_fingerprint" not in summaries[0] and "grant_ids" not in summaries[0]
        audits = pilot.get(f"audit-events?request_id={rid}")["items"]
        assert {event["action"] for event in audits} == {"sql.admitted", "sql.succeeded"}
        assert all("details" not in event for event in audits)
        for row in audits:
            assert row["actor_type"] == "agent"
            assert row["actor_name"] == token["name"] and row["actor_id"] == token["id"]
        audit_detail = pilot.get(f"audit-events/{audits[0]['id']}")
        assert {key: value for key, value in audit_detail.items() if key != "details"} == audits[0]
        audit_id = audits[0]["id"]
        filtered_path = f"audit-events?request_id={rid}&exclude_sql_execution=true&limit=1"
        filtered = pilot.get(filtered_path)
        assert filtered["total"] == 0 and filtered["items"] == []
        path = f"/api/admin/sql-requests/{rid}/sql"
        with pilot.as_role("approver") as headers:
            assert client.get(path, headers=headers).status_code == 403
        with (
            pilot.as_role("owner") as headers,
            psycopg.connect(env.migration_dsn, autocommit=True) as management,
        ):
            management.execute("""
                ALTER TABLE gateway.audit_events ADD CONSTRAINT test_sql_read_audit_unavailable
                CHECK (action <> 'sql.original_read') NOT VALID
            """)
            try:
                unavailable = client.get(path, headers=headers)
                assert unavailable.status_code == 503 and original not in unavailable.text
            finally:
                management.execute(
                    "ALTER TABLE gateway.audit_events DROP CONSTRAINT test_sql_read_audit_unavailable"
                )
            raw = client.get(path, headers=headers)
            assert raw.status_code == 200 and raw.json() == {"sql": original}
            assert raw.headers["cache-control"] == "no-store"
            assert any(
                event["action"] == "sql.original_read"
                for event in pilot.get(f"audit-events?request_id={rid}")["items"]
            )
            filtered = pilot.get(filtered_path)
            assert filtered["total"] == 1
            assert [item["action"] for item in filtered["items"]] == ["sql.original_read"]
            assert pilot.get(f"{filtered_path}&offset=1")["items"] == []
            with psycopg.connect(env.migration_dsn) as management:
                stored = management.execute(
                    "SELECT ciphertext, expires_at - created_at "
                    "FROM gateway.sql_request_originals JOIN gateway.sql_requests USING (request_id) "
                    "WHERE request_id=%s",
                    (rid,),
                ).fetchone()
                assert stored is not None and original.encode() not in stored[0]
                assert stored[1].days == 90
                management.execute(
                    "UPDATE gateway.sql_request_originals SET expires_at=now() WHERE request_id=%s",
                    (rid,),
                )
            assert client.get(path, headers=headers).status_code == 404
            with psycopg.connect(env.settings.management_dsn) as management:
                management.execute("SELECT gateway.purge_expired_sql_originals()")
                assert (
                    management.execute(
                        "SELECT 1 FROM gateway.sql_request_originals WHERE request_id=%s", (rid,)
                    ).fetchone()
                    is None
                )
            assert pilot.get(f"sql-requests/{rid}")["row_count"] == 2
        with pilot.as_role("owner") as headers:
            assert (
                client.get(f"/api/admin/permission-changes/{audit_id}", headers=headers).status_code
                == 404
            )
        # Details still require an administrator session.
        client.cookies.clear()
        assert client.get(f"/api/admin/audit-events/{audit_id}").status_code == 401
        pilot.execute("SELECT * FROM pilot.order_summary")
        # A named table grant must not silently expand to newly attached descendants.
        with psycopg.connect(env.business_owner_dsn, autocommit=True) as business:
            business.execute("CREATE TABLE pilot.extra_orders () INHERITS (pilot.orders)")
            try:
                business.execute("INSERT INTO pilot.extra_orders (id,label) VALUES (0,'extra')")
                assert pilot.execute().json()["rows"] == [[1], [2]]
                pilot.execute(
                    "SELECT id FROM pilot.extra_orders", expected=403, code="object_not_granted"
                )
            finally:
                business.execute("DROP TABLE pilot.extra_orders")
        pilot.execute(
            "SELECT o.id FROM pilot.orders o CROSS JOIN pilot.denied d",
            expected=403,
            code="object_not_granted",
        )
        pilot.execute("SELECT id FROM orders", expected=422, code="unsupported_sql")

        person = {"chat_type": "p2p", "chat_id": "oc_direct", "sender_open_id": "ou_direct"}
        pilot.execute(context=person, expected=403, code="object_not_granted")
        before_oa_disabled = pilot.get("approvals")["total"]
        disabled = pilot.post(
            "approvals",
            {
                "subject_type": "person",
                "subject_id": "ou_direct",
                "app_id": "cli_pilot",
                "reason": "OA disabled",
                "objects": [{"schema": "pilot", "object_name": "orders"}],
            },
            status=503,
        )
        assert disabled.json()["error"]["code"] == "oa_disabled"
        assert pilot.get("approvals")["total"] == before_oa_disabled
        direct = {"subject_type": "person", "subject_id": "ou_direct", "name": "Direct user"}
        created_direct = pilot.post("feishu-subjects", direct).json()
        assert {key: created_direct[key] for key in direct} == direct
        assert pilot.get("feishu-subjects?subject_type=person")["items"] == [created_direct]
        assert len(pilot.get("feishu-subjects")["items"]) == 2
        req = pilot.legacy_application("person", "ou_direct", ["orders"], requested_by=owner["id"])
        pilot.post(f"approvals/{req['id']}/decisions", decision, who="approver")
        pilot.execute(context=person)
        assert pilot.execute(ALL_TABLE_METADATA, context=person).json()["rows"] == [
            ["orders", "BASE TABLE"]
        ]
        assert (
            pilot.execute(
                ALL_TABLE_METADATA, context={**person, "sender_open_id": "ou_other"}
            ).json()["rows"]
            == []
        )
        pilot.execute(
            context={**person, "chat_type": "group", "chat_id": "oc_unregistered"},
            expected=403,
            code="object_not_granted",
        )
        pilot.post(
            "feishu-subjects",
            {"subject_type": "person", "subject_id": "ou_declined", "name": "Declined user"},
        )
        denied_scope = pilot.legacy_application(
            "person", "ou_declined", ["orders"], requested_by=owner["id"]
        )
        pilot.post(
            f"approvals/{denied_scope['id']}/decisions",
            {"decision": "rejected", "reason": "not needed"},
            who="approver",
        )
        pilot.execute(
            context={**person, "sender_open_id": "ou_declined"},
            expected=403,
            code="object_not_granted",
        )
        personal_grant = next(
            row for row in pilot.get("permissions")["items"] if row["subject_type"] == "person"
        )
        grant_route = "object-catalog/grants?schema=pilot&object_name=orders"
        pending_before = pilot.get("dashboard")["pending_approvals"]
        scoped_app = pilot.legacy_application(
            "group",
            "oc_pilot_group",
            ["orders"],
            requested_by=owner["id"],
            tenant_key="second_tenant",
        )
        assert pilot.get("dashboard")["pending_approvals"] == pending_before
        blocked = pilot.post(
            f"approvals/{scoped_app['id']}/decisions", decision, who="approver", status=403
        )
        assert blocked.json()["error"]["code"] == "oa_scope_not_enabled"
        other_token = pilot.post(
            "execution-tokens", {"name": "scope test", "app_id": "other_app", "expires_in_days": 1}
        ).json()["token"]
        pilot.execute(
            context={"app_id": "other_app"},
            token=other_token,
        )
        subject_grants = pilot.get("feishu-subjects/group/oc_pilot_group/object-grants")["items"]
        assert subject_grants and all("tenant_key" not in row for row in subject_grants)
        assert all(row["approval_id"] is not None for row in subject_grants)
        assert pilot.get("feishu-subjects/person/ou_declined/object-grants")["total"] == 0
        current = pilot.get(grant_route)
        assert {
            (g["subject_type"], g["subject_id"], g["subject_name"]) for g in current["items"]
        } == {
            ("group", "oc_pilot_group", "Pilot group renamed"),
            ("person", "ou_direct", "Direct user"),
        }
        assert all(g["status"] == "effective" for g in current["items"])
        assert pilot.get(f"{grant_route}&limit=1")["total"] == 2
        assert pilot.get(f"{grant_route}&subject_type=person")["total"] == 1
        groups = pilot.get(f"{grant_route}&subject_type=group&include_inactive=true")["items"]
        assert [(g["subject_name"], g["status"]) for g in groups] == [
            ("Pilot group renamed", "effective"),
        ]
        assert "tenant_key" not in groups[0]
        assert (
            pilot.get("object-catalog/grants?schema=pilot&object_name=order_summary")["total"] == 1
        )
        with pilot.as_role("approver") as headers:
            assert client.get(f"/api/admin/{grant_route}", headers=headers).status_code == 200
            assert (
                client.get(
                    "/api/admin/object-catalog/grants?schema=wrong&object_name=orders",
                    headers=headers,
                ).status_code
                == 404
            )
        client.cookies.clear()
        assert client.get(f"/api/admin/{grant_route}").status_code == 401
        pilot.delete(f"object-grants/{personal_grant['id']}")
        pilot.execute(context=person, expected=403, code="object_not_granted")
        assert pilot.execute(ALL_TABLE_METADATA, context=person).json()["rows"] == []
        assert pilot.get(f"{grant_route}&subject_type=person")["items"] == []
        history = pilot.get(f"{grant_route}&subject_type=person&include_inactive=true")["items"]
        assert [(g["id"], g["status"]) for g in history] == [(personal_grant["id"], "revoked")]

        with psycopg.connect(env.migration_dsn, autocommit=True) as management:
            management.execute("ALTER TABLE gateway.audit_events RENAME TO audit_unavailable")
            try:
                caplog.clear()
                with caplog.at_level(logging.WARNING, logger="gateway.execution"):
                    unavailable = pilot.execute(expected=503, code="audit_unavailable")
                assert unavailable.headers["x-request-id"] in caplog.text
                assert "admission audit unavailable" in caplog.text
                assert "error_type=" in caplog.text and "detail=" in caplog.text
                pilot.execute(TABLE_METADATA, expected=503, code="audit_unavailable")
            finally:
                management.execute("ALTER TABLE gateway.audit_unavailable RENAME TO audit_events")
        with psycopg.connect(env.migration_dsn, autocommit=True) as management:
            management.execute(
                "ALTER TABLE gateway.audit_events ADD CONSTRAINT test_completion_unavailable "
                "CHECK (action <> 'sql.succeeded') NOT VALID"
            )
            try:
                before_usage = catalog_usage()
                response = pilot.execute(expected=503, code="execution_outcome_pending")
                assert catalog_usage() == before_usage
                pending_id = response.headers["x-request-id"]
                assert "rows" not in response.json()
                assert pilot.get(f"sql-requests/{pending_id}")["status"] == "executing"
                assert [
                    row["action"]
                    for row in pilot.get(f"audit-events?request_id={pending_id}")["items"]
                ] == ["sql.admitted"]
            finally:
                management.execute(
                    "ALTER TABLE gateway.audit_events DROP CONSTRAINT test_completion_unavailable"
                )

        # Real row payload and lock behavior verify byte limits and cancellation clean-up.
        with psycopg.connect(env.business_owner_dsn, autocommit=True) as business:
            business.execute("UPDATE pilot.orders SET label=repeat('x', 3000) WHERE id=1")
            response = pilot.execute("SELECT label FROM pilot.orders WHERE id=1")
            assert response.json()["rows"] == [] and response.json()["truncated"]
            assert len(response.content) <= env.settings.max_result_bytes
        with psycopg.connect(env.business_owner_dsn) as blocker:
            blocker.execute("LOCK TABLE pilot.orders IN ACCESS EXCLUSIVE MODE")
            pilot.execute(expected=504, code="execution_timed_out")
        pilot.execute()

        with pilot.as_role("approver") as headers:
            settings_path = "/api/admin/object-catalog/settings"
            assert client.get(settings_path, headers=headers).status_code == 403
            assert (
                client.patch(
                    settings_path,
                    headers=headers,
                    json={"excluded_schemas": [], "excluded_prefixes": []},
                ).status_code
                == 403
            )

        with pilot.as_role("owner") as headers:
            resp = client.patch(
                f"/api/admin/administrators/{approver['id']}",
                headers=headers,
                json={"enabled": False},
            )
        assert resp.status_code == 200
        with pilot.as_role("approver") as headers:
            assert client.get("/api/admin/auth/me", headers=headers).status_code == 401
        pilot.delete(f"execution-tokens/{token['id']}")
        pilot.execute(expected=401, code="invalid_execution_token")

        # The same ID can be registered for both subject types without mixing their names.
        pilot.post(
            "feishu-subjects",
            {"subject_type": "person", "subject_id": "oc_pilot_group", "name": "Pilot person"},
        )
        for kind, name in (("group", "Pilot group renamed"), ("person", "Pilot person")):
            subjects = pilot.get(f"feishu-subjects?record_id=oc_pilot_group&subject_type={kind}")
            assert subjects["total"] == 1 and subjects["items"][0]["name"] == name
        assert pilot.get("feishu-subjects?record_id=oc_pilot")["total"] == 0
        historical = pilot.legacy_application(
            "person", "oc_pilot_group", ["orders"], requested_by=owner["id"]
        )
        assert historical["subject_name"] == "Pilot person"
        matching = [
            row["subject_name"]
            for row in pilot.get("approvals")["items"]
            if row["id"] == historical["id"]
        ]
        assert matching == ["Pilot person"]


@pytest.mark.integration
def test_direct_object_grants(env: Environment) -> None:
    settings = replace(env.settings, source_id="configured_audit_label")
    with TestClient(create_app(settings), base_url="http://127.0.0.1:8000") as client:
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        existing = next(
            (
                row
                for row in pilot.get("administrators")["items"]
                if row["username"] == env.approver_username
            ),
            None,
        )
        if existing is None:
            pilot.post("administrators", {"username": env.approver_username, "role": "approver"})
        elif not existing["enabled"]:
            with pilot.as_role("owner") as headers:
                assert (
                    client.patch(
                        f"/api/admin/administrators/{existing['id']}",
                        headers=headers,
                        json={"enabled": True},
                    ).status_code
                    == 200
                )
        approver, pilot.approver_cookie = pilot.login(env.approver_username, env.approver_password)
        pilot.approver_csrf = approver["csrf_token"]
        approvals = pilot.get("approvals")["total"]
        subject = "fixture_direct_grant"
        scope = {"app_id": "direct_fixture"}
        route = f"feishu-subjects/person/{subject}/object-grants"
        token_body = {"name": "direct fixture", "expires_in_days": 1, **scope}
        refs = [{"schema": "pilot", "object_name": value} for value in ("orders", "order_summary")]
        payload = {"objects": refs}
        pilot.post(
            "feishu-subjects",
            {"subject_type": "person", "subject_id": subject, "name": "Direct fixture"},
        )
        pilot.post(
            "execution-tokens", {**token_body, "tenant_key": "another_direct_tenant"}, status=422
        )
        token = pilot.post("execution-tokens", token_body).json()
        assert "tenant_key" not in token
        second = pilot.post("execution-tokens", token_body).json()
        pilot.post(route, payload, who="approver", status=403)
        with pilot.as_role("owner") as headers:
            del headers["X-CSRF-Token"]
            assert (
                client.post(f"/api/admin/{route}", headers=headers, json=payload).status_code == 403
            )
        pilot.post(f"feishu-subjects/group/{subject}/object-grants", payload, status=404)
        pilot.post(
            route,
            {**payload, "objects": [refs[0], {"schema": "pilot", "object_name": "missing"}]},
            status=422,
        )
        pilot.post(route, {**payload, "objects": [refs[0], refs[0]]}, status=422)

        def grants():
            return [
                row for row in pilot.get("permissions")["items"] if row["subject_id"] == subject
            ]

        with psycopg.connect(env.migration_dsn, autocommit=True) as conn:
            conn.execute(
                "ALTER TABLE gateway.audit_events ADD CONSTRAINT direct_test_audit_block "
                "CHECK (action <> 'grant.direct_created') NOT VALID"
            )
            try:
                pilot.post(route, payload, status=503)
                assert grants() == []
            finally:
                conn.execute(
                    "ALTER TABLE gateway.audit_events DROP CONSTRAINT direct_test_audit_block"
                )
        assert grants() == []
        first = pilot.post(route, payload).json()
        assert first["created"] == 2 and first["existing"] == 0 and first["audit_event_id"]
        summary = pilot.get(f"feishu-subjects?record_id={subject}&subject_type=person")["items"][0]
        assert summary["active_objects"] == summary["grant_sources"] == 2
        exact = pilot.get("object-catalog?schema=pilot&object_name=orders")
        assert exact["total"] == 1 and exact["items"][0]["object_name"] == "orders"
        assert pilot.get("object-catalog?schema=pilot&object_name=order")["total"] == 0
        changes = pilot.get(
            f"permission-changes?subject_type=person&subject_id={subject}"
            "&schema=pilot&object_name=orders"
        )["items"]
        assert [change["action"] for change in changes] == ["grant.direct_created"]
        assert pilot.get("permission-changes?schema=pilot&object_name=missing")["total"] == 0
        second_grant = pilot.post(route, payload).json()
        assert second_grant["created"] == 0 and second_grant["existing"] == 2
        picker = f"feishu-subjects/person/{subject}/object-catalog"
        assert pilot.get(route)["total"] == 2
        assert all("tenant_key" not in row for row in pilot.get(route)["items"])
        assert pilot.get(f"{picker}?grant_status=granted&limit=1")["total"] == 2
        assert pilot.get(f"{picker}?search=order_summary")["items"][0]["granted"] is True
        assert pilot.get(f"{picker}?grant_status=ungranted&search=order_summary")["total"] == 0
        pilot.post(
            f"{route}/revoke",
            {"grant_ids": [pilot.get(route)["items"][0]["id"]]},
            who="approver",
            status=403,
        )
        with pilot.as_role("approver") as headers:
            assert client.get(f"/api/admin/{route}", headers=headers).json()["total"] == 2
            assert client.get(f"/api/admin/{picker}", headers=headers).status_code == 403
            assert (
                client.get(
                    f"/api/admin/{route.replace('/person/', '/group/')}", headers=headers
                ).status_code
                == 404
            )
        active = grants()
        assert len(active) == 2 and all(g["approval_id"] is None for g in active)
        filtered = pilot.get(
            "permissions?subject_type=person&subject_search=Direct%20fixture"
            "&status=active&source=direct"
        )
        assert filtered["total"] == 2 and {row["id"] for row in filtered["items"]} == {
            row["id"] for row in active
        }
        assert pilot.get("permissions?subject_type=group&source=direct")["total"] == 0
        assert pilot.get("approvals")["total"] == approvals
        change = pilot.get("permission-changes")["items"][0]
        assert change["action"] == "grant.direct_created"
        assert change["actor_type"] == "administrator"
        assert change["actor_id"] == owner["id"] and change["actor_name"] == owner["username"]
        for route_name in ("permission-changes", "audit-events"):
            detail = pilot.get(f"{route_name}/{change['id']}")
            details = detail.pop("details")
            assert detail == change
            assert "tenant_key" not in details
            assert set(details["grant_ids"]) == {g["id"] for g in active}
        context = {**scope, "chat_type": "p2p", "sender_open_id": subject}
        success = pilot.execute(context=context, token=token["token"])
        request_id = success.headers["x-request-id"]
        sql_record = pilot.get(f"sql-requests/{request_id}")
        assert "tenant_key" not in sql_record
        assert sql_record["source_id"] == settings.source_id
        pilot.execute(
            context=context,
            token=token["token"],
            extra_fields={"data_source_id": settings.source_id},
            expected=422,
            code="invalid_request",
        )
        with psycopg.connect(env.migration_dsn) as conn:
            assert conn.execute(
                "SELECT details->>'tenant_key' FROM gateway.audit_events WHERE id=%s",
                (change["id"],),
            ).fetchone() == (None,)
            assert conn.execute(
                "SELECT tenant_key FROM gateway.sql_requests WHERE request_id=%s", (request_id,)
            ).fetchone() == (env.settings.feishu_tenant_key,)
        pilot.execute(
            context={**context, "chat_type": "group", "chat_id": subject},
            token=token["token"],
            expected=403,
            code="object_not_granted",
        )
        pilot.execute(
            context={**context, "tenant_key": "another_direct_tenant"},
            token=token["token"],
            expected=422,
            code="invalid_request",
        )
        pilot.execute(context=context, token=token["token"])
        other_scope = {"app_id": "another_direct_app"}
        other_token = pilot.post("execution-tokens", {**token_body, **other_scope}).json()
        pilot.execute(context={**context, **other_scope}, token=other_token["token"])
        pilot.delete(f"execution-tokens/{other_token['id']}")
        orders = next(g for g in active if g["object_name"] == "orders")
        pilot.delete(f"object-grants/{orders['id']}")
        assert pilot.get(route)["total"] == 1
        assert pilot.get(f"{picker}?grant_status=granted")["total"] == 1

        pilot.execute(
            context=context, token=token["token"], expected=403, code="object_not_granted"
        )
        regrant = pilot.post(route, payload).json()
        assert regrant["created"] == 1 and regrant["existing"] == 1
        pilot.delete(f"execution-tokens/{token['id']}")
        pilot.execute(context=context, token=second["token"])
        pilot.delete(f"execution-tokens/{second['id']}")
        no_scope_result = pilot.post(route, payload).json()
        assert no_scope_result["created"] == 0 and no_scope_result["existing"] == 2

        assert_dashboard(pilot, active)


def assert_dashboard(pilot: Pilot, grants: list[dict[str, Any]]) -> None:
    path = "/api/admin/dashboard"
    pilot.cli.cookies.clear()
    assert pilot.cli.get(path, headers={"Origin": ORIGIN}).status_code == 401
    with pilot.as_role("approver") as headers:
        assert pilot.cli.get(path + "?range=invalid", headers=headers).status_code == 422

    midnight = datetime.now(ZoneInfo("Asia/Hong_Kong")).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    yesterday = midnight - timedelta(days=1)
    grant_ids = [g["id"] for g in grants]
    category_app_id = f"cli_dashboard_{uuid4().hex[:12]}"
    category_request_id = uuid4().hex
    samples = [
        ("succeeded", yesterday, [*grant_ids, grant_ids[0]]),
        ("failed", yesterday + timedelta(hours=1), grant_ids[:1]),
        ("denied", yesterday + timedelta(hours=1), grant_ids),
        ("executing", yesterday + timedelta(hours=1), []),
        ("timed_out", yesterday + timedelta(hours=1), []),
        ("cancelled", yesterday + timedelta(hours=1), []),
        ("succeeded", midnight - timedelta(days=7), []),
        ("succeeded", midnight - timedelta(days=30), []),
    ]
    with psycopg.connect(pilot.env.migration_dsn) as conn:
        request_ids = [uuid4().hex for _ in samples]
        with conn.cursor() as cursor:
            admin_row = cursor.execute(
                "SELECT id FROM gateway.administrators ORDER BY created_at, id LIMIT 1"
            ).fetchone()
            assert admin_row is not None
            admin_id = admin_row[0]
            cursor.execute(
                "INSERT INTO gateway.gateway_app_categories (name, created_by, updated_by) "
                "VALUES (%s, %s, %s) ON CONFLICT (name) DO NOTHING",
                ("分类联调", admin_id, admin_id),
            )
            cursor.execute(
                """INSERT INTO gateway.gateway_apps
                   (app_id, tenant_key, display_name, category, source_id, status,
                    enabled_capabilities, created_by, updated_by)
                   VALUES (%s, %s, %s, %s, %s, 'pending', '{}', %s, %s)""",
                (
                    category_app_id,
                    pilot.env.settings.feishu_tenant_key,
                    "Dashboard category fixture",
                    "分类联调",
                    pilot.env.settings.source_id,
                    admin_id,
                    admin_id,
                ),
            )
            cursor.executemany(
                "INSERT INTO gateway.sql_requests (request_id, status, created_at, grant_ids) "
                "VALUES (%s, %s, %s, %s)",
                [
                    (rid, status, ts, Jsonb(ids))
                    for rid, (status, ts, ids) in zip(request_ids, samples, strict=True)
                ],
            )
            cursor.execute(
                "INSERT INTO gateway.sql_requests "
                "(request_id, app_id, status, created_at, grant_ids) "
                "VALUES (%s, %s, 'succeeded', %s, %s)",
                (category_request_id, category_app_id, yesterday + timedelta(hours=2), Jsonb([])),
            )
        conn.commit()
        try:
            with pilot.as_role("approver") as headers:
                response = pilot.cli.get(path + "?range=yesterday", headers=headers)
            assert response.status_code == 200, response.text
            assert response.headers["cache-control"] == "no-store"
            data = response.json()
            assert data["timezone"] == "Asia/Hong_Kong"
            assert data["granularity"] == "hour"
            assert data["counts"] == {
                "total": 7,
                "succeeded": 2,
                "failed": 1,
                "denied": 1,
                "executing": 1,
                "timed_out": 1,
                "cancelled": 1,
            }
            assert [bucket["total"] for bucket in data["trend"]] == [1, 5, 1] + [0] * 21
            assert datetime.fromisoformat(data["trend"][0]["start"]) == yesterday
            assert data["categories"] == [
                {
                    "category": "未分类",
                    "total": 6,
                    "succeeded": 1,
                    "failed": 1,
                    "denied": 1,
                    "executing": 1,
                    "timed_out": 1,
                    "cancelled": 1,
                },
                {
                    "category": "分类联调",
                    "total": 1,
                    "succeeded": 1,
                    "failed": 0,
                    "denied": 0,
                    "executing": 0,
                    "timed_out": 0,
                    "cancelled": 0,
                },
            ]
            assert data["objects"] == [
                {"schema": g["schema"], "object_name": g["object_name"], "request_count": count}
                for g, count in sorted(
                    zip(grants, (1, 1), strict=True),
                    key=lambda x: (x[0]["schema"], x[0]["object_name"]),
                )
            ]
            today = pilot.get("dashboard?range=today")
            three_days = pilot.get("dashboard?range=last_3_days")
            assert len(three_days["trend"]) == 3
            weekly = pilot.get("dashboard")
            monthly = pilot.get("dashboard?range=last_30_days")
            assert weekly["granularity"] == monthly["granularity"] == "day"
            assert len(weekly["trend"]) == 7 and len(monthly["trend"]) == 30
            assert len(today["trend"]) == 24
            window = (
                "?started_at="
                + data["start"].replace("+", "%2B")
                + "&ended_at="
                + data["end"].replace("+", "%2B")
            )
            assert pilot.get("sql-requests" + window + "&status=denied")["total"] == 1
            assert pilot.get("sql-requests" + window + "&status=exception")["total"] == 4
            assert pilot.get("sql-requests" + window + "&status=execution_error")["total"] == 3
            assert pilot.get("sql-requests" + window + "&status=admitted")["total"] == 6
            assert (
                pilot.get(
                    "sql-requests"
                    + window
                    + "&status=admitted&object_ref="
                    + grants[0]["schema"]
                    + "."
                    + grants[0]["object_name"]
                )["total"]
                == 2
            )
            assert pilot.get("sql-requests" + window + "&sender_key=missing")["total"] == 0
            assert pilot.get("sql-requests" + window + "&subject_key=missing")["total"] == 0
            assert data["usage"]
            with pilot.as_role("approver") as headers:
                for bad in (
                    "status=bogus",
                    "started_at=2020-01-01",
                    "started_at=2021-01-01T00:00:00Z&ended_at=2020-01-01T00:00:00Z",
                ):
                    assert (
                        pilot.cli.get("/api/admin/sql-requests?" + bad, headers=headers).status_code
                        == 422
                    )
            assert weekly["counts"]["total"] == today["counts"]["total"] + 7
            assert monthly["counts"]["total"] == weekly["counts"]["total"] + 1
            assert today["pending_approvals"] == data["pending_approvals"]
        finally:
            conn.execute(
                "DELETE FROM gateway.sql_requests WHERE request_id = ANY(%s)",
                ([*request_ids, category_request_id],),
            )
            conn.execute("DELETE FROM gateway.gateway_apps WHERE app_id=%s", (category_app_id,))


@pytest.mark.integration
def test_batch_revoke_subject_grants(env: Environment) -> None:
    with TestClient(
        create_app(env.settings), base_url="http://127.0.0.1:8000", client=("127.0.0.3", 50000)
    ) as client:
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        subject = "fixture_batch_revoke"
        group_route = f"feishu-subjects/group/{subject}/object-grants"
        person_route = f"feishu-subjects/person/{subject}/object-grants"
        revoke_route = f"{group_route}/revoke"
        scope = {"app_id": "batch_fixture"}
        other_scope = {"app_id": "batch_other_app"}
        token_body = {"name": "Batch fixture", "expires_in_days": 1}
        token = pilot.post("execution-tokens", {**token_body, **scope}).json()
        other_token = pilot.post("execution-tokens", {**token_body, **other_scope}).json()
        refs = [{"schema": "pilot", "object_name": name} for name in ("orders", "order_summary")]
        for kind in ("group", "person"):
            pilot.post(
                "feishu-subjects",
                {"subject_type": kind, "subject_id": subject, "name": "Batch fixture"},
            )
        pilot.post(group_route, {"objects": refs})
        pilot.post(person_route, {"objects": refs[:1]})
        rows = pilot.get(group_route)["items"]
        selected = {next(row["id"] for row in rows if row["object_name"] == "orders")}
        retained = next(row["id"] for row in rows if row["id"] not in selected)
        foreign = pilot.get(person_route)["items"][0]["id"]
        # Apply the search before counting and paging, not just to the current page.
        assert pilot.get(f"{group_route}?limit=1")["items"] == rows[:1]
        assert pilot.get(f"{group_route}?limit=1&search=%20PILOT.ORDERS%20") == {
            "items": rows[1:],
            "total": 1,
            "offset": 0,
            "limit": 1,
        }
        second = pilot.get(f"{group_route}?limit=1&offset=1&search=PILOT")
        assert second["items"] == rows[1:]
        assert second["total"] == 2
        assert pilot.get(f"{group_route}?search=_")["items"] == rows[:1]
        assert pilot.get(f"{group_route}?search=%25")["total"] == 0
        assert pilot.get(f"{person_route}?search=SUMMARY")["total"] == 0
        with pilot.as_role("owner") as headers:
            for invalid_search in ("a" * 128, "\x00"):
                response = client.get(
                    f"/api/admin/{group_route}", params={"search": invalid_search}, headers=headers
                )
                assert response.status_code == 422
        body = {"grant_ids": sorted(selected)}
        context = {**scope, "chat_id": subject}
        pilot.execute(context=context, token=token["token"])

        with pilot.as_role("owner") as headers:
            del headers["X-CSRF-Token"]
            assert (
                client.post(f"/api/admin/{revoke_route}", headers=headers, json=body).status_code
                == 403
            )
        for ids in ([], [retained, retained], ["invalid"], [f"{i:032x}" for i in range(51)]):
            pilot.post(revoke_route, {"grant_ids": ids}, status=422)
        for invalid in (foreign, "0" * 32):
            pilot.post(revoke_route, {"grant_ids": [*selected, invalid]}, status=404)
        assert pilot.get(group_route)["items"] == rows

        with psycopg.connect(env.migration_dsn, autocommit=True) as conn:
            conn.execute(
                "ALTER TABLE gateway.audit_events ADD CONSTRAINT batch_test_audit_block "
                "CHECK (action <> 'grant.revoked') NOT VALID"
            )
            try:
                pilot.post(revoke_route, body, status=503)
                assert pilot.get(group_route)["items"] == rows
            finally:
                conn.execute(
                    "ALTER TABLE gateway.audit_events DROP CONSTRAINT batch_test_audit_block"
                )

        for _ in range(2):
            pilot.post(revoke_route, body, status=204)
        assert [row["id"] for row in pilot.get(group_route)["items"]] == [retained]
        assert [row["id"] for row in pilot.get(person_route)["items"]] == [foreign]
        assert pilot.get(f"{group_route}?search=orders")["total"] == 0
        assert [row["id"] for row in pilot.get(f"{person_route}?search=orders")["items"]] == [
            foreign
        ]
        history = {row["id"]: row for row in pilot.get("permissions")["items"]}
        assert all(history[grant_id]["revoked_at"] for grant_id in selected)
        changes = [
            row["resource"]
            for row in pilot.get("permission-changes")["items"]
            if row["action"] == "grant.revoked" and row["resource"] in selected
        ]
        assert sorted(changes) == sorted(selected)
        pilot.execute(
            context=context, token=token["token"], expected=403, code="object_not_granted"
        )
        pilot.execute(
            context={**context, **other_scope},
            token=other_token["token"],
            expected=403,
            code="object_not_granted",
        )


@pytest.mark.integration
def test_agent_authorized_objects(env: Environment, monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app(env.settings)
    # Use a separate ASGI peer so fixture setup does not consume other tests' login budget.
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.2", 50000)) as client:
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        subject_id = "fixture_discovery_subject"
        scope = {"app_id": "discovery_fixture"}
        token_body = {"name": "Discovery fixture", "expires_in_days": 1, **scope}
        token = pilot.post("execution-tokens", token_body).json()
        other_token = pilot.post(
            "execution-tokens", {**token_body, "app_id": "discovery_other_app"}
        ).json()
        headers = {"Authorization": f"Bearer {token['token']}"}
        ctx = {
            **scope,
            "chat_type": "group",
            "chat_id": subject_id,
            "sender_open_id": subject_id,
            "message_id": "om_discovery_fixture",
        }
        body = {"feishu_context": ctx}
        path = "/api/sql-authorized-objects"
        for subject_type, object_name in (("group", "orders"), ("person", "order_summary")):
            pilot.post(
                "feishu-subjects",
                {"subject_type": subject_type, "subject_id": subject_id, "name": "Discovery"},
            )
            pilot.post(
                f"feishu-subjects/{subject_type}/{subject_id}/object-grants",
                {"objects": [{"schema": "pilot", "object_name": object_name}]},
            )

        pending = pilot.legacy_application(
            "group", subject_id, ["order_summary"], requested_by=owner["id"], **scope
        )
        assert pending["status"] == "pending"
        pilot.execute(
            "SELECT 1 FROM pilot.order_summary",
            context=ctx,
            token=token["token"],
            expected=403,
            code="object_not_granted",
        )

        def business_connection_forbidden() -> None:
            pytest.fail("Object discovery must not check out a business database connection")

        monkeypatch.setattr(
            app.state.services.execution, "connection", business_connection_forbidden
        )
        group = client.post(path, json=body, headers=headers)
        assert group.status_code == 200, group.text
        request_id = group.headers["x-request-id"]
        assert group.json() == {
            "request_id": request_id,
            "items": [{"schema": "pilot", "object_name": "orders", "kind": "table"}],
        }
        person = client.post(
            path, json={**body, "feishu_context": {**ctx, "chat_type": "p2p"}}, headers=headers
        )
        assert person.status_code == 200, person.text
        assert person.json()["items"] == [
            {"schema": "pilot", "object_name": "order_summary", "kind": "view"}
        ]
        ungranted = client.post(
            path,
            json=body,
            headers={"Authorization": f"Bearer {other_token['token']}"},
        )
        assert ungranted.status_code == 403
        assert ungranted.json()["error"]["code"] == "source_scope_mismatch"

        for payload, auth, status, code in (
            (body, {}, 401, "invalid_execution_token"),
            ({**body, "data_source_id": env.settings.source_id}, headers, 422, "invalid_request"),
            (
                {**body, "feishu_context": {**ctx, "app_id": "other_app"}},
                headers,
                403,
                "source_scope_mismatch",
            ),
            ({**body, "subject_id": "override"}, headers, 422, "invalid_request"),
            (
                {**body, "feishu_context": {**ctx, "tenant_key": "discovery_other_tenant"}},
                headers,
                422,
                "invalid_request",
            ),
        ):
            denied = client.post(path, json=payload, headers=auth)
            assert denied.status_code == status, denied.text
            assert denied.json()["error"]["code"] == code
            assert "items" not in denied.json()

        grants = pilot.get(f"feishu-subjects/group/{subject_id}/object-grants")["items"]
        pilot.delete(f"object-grants/{grants[0]['id']}")
        empty = client.post(path, json=body, headers=headers)
        assert empty.status_code == 200 and empty.json()["items"] == []
        pilot.delete(f"execution-tokens/{other_token['id']}")
        revoked = client.post(
            path,
            json=body,
            headers={"Authorization": f"Bearer {other_token['token']}"},
        )
        assert revoked.status_code == 401

        with psycopg.connect(env.migration_dsn, autocommit=True) as conn:
            audit_row = conn.execute(
                "SELECT actor, action, details FROM gateway.audit_events WHERE request_id=%s",
                (request_id,),
            ).fetchone()
            assert audit_row is not None
            assert audit_row[:2] == (f"agent:{token['id']}", "sql_authorized_objects.listed")
            assert audit_row[2] == {
                "tool": "list_tables",
                "app_id": "discovery_fixture",
                "subject_type": "group",
                "subject_id": subject_id,
                "chat_type": "group",
                "message_id": "om_discovery_fixture",
                "source_id": env.settings.source_id,
                "object_count": 1,
            }
            assert (
                conn.execute(
                    "SELECT 1 FROM gateway.sql_requests WHERE request_id=%s", (request_id,)
                ).fetchone()
                is None
            )
            conn.execute(
                "ALTER TABLE gateway.audit_events ADD CONSTRAINT discovery_test_audit_block "
                "CHECK (action <> 'sql_authorized_objects.listed') NOT VALID"
            )
            try:
                failed = client.post(path, json=body, headers=headers)
                assert failed.status_code == 503 and "items" not in failed.json()
                assert failed.json()["error"]["code"] == "audit_unavailable"
            finally:
                conn.execute(
                    "ALTER TABLE gateway.audit_events DROP CONSTRAINT discovery_test_audit_block"
                )


@pytest.mark.integration
def test_direct_grant_reviewed_catalog_objects(env: Environment) -> None:
    with (
        psycopg.connect(env.migration_dsn, autocommit=True) as management,
        psycopg.connect(env.business_owner_dsn, autocommit=True) as business,
        TestClient(create_app(env.settings), base_url="http://127.0.0.1:8000") as client,
    ):
        management.execute("SELECT pg_advisory_lock(740617093)")
        business.execute("CREATE TABLE pilot.review_candidate (id integer)")
        business.execute("INSERT INTO pilot.review_candidate VALUES (1)")
        business.execute("CREATE VIEW pilot.review_view AS SELECT id FROM pilot.review_candidate")
        business.execute("GRANT SELECT ON pilot.review_candidate, pilot.review_view TO gw_reader")
        management.execute("""
            INSERT INTO gateway.catalog_objects (schema, object_name, kind) VALUES
              ('pilot', 'review_candidate', 'table'), ('pilot', 'review_view', 'view'),
              ('pilot', 'review_spare', 'table'),
              ('pilot', 'review_foreign', 'foreign_table'), ('public', 'review_hidden', 'table'),
              ('pg_catalog', 'review_system', 'table')
            ON CONFLICT DO NOTHING
        """)
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        subject = "catalog_review_fixture"
        scope = {"app_id": "catalog_fixture"}
        route = f"feishu-subjects/person/{subject}/object-grants"
        pilot.post(
            "feishu-subjects", {"subject_type": "person", "subject_id": subject, "name": subject}
        )
        token = pilot.post(
            "execution-tokens", {**scope, "name": subject, "expires_in_days": 1}
        ).json()
        candidate = {"schema": "pilot", "object_name": "review_candidate"}
        payload = {"objects": [candidate]}
        reviewed = {
            **payload,
            "objects": [candidate, {"schema": "pilot", "object_name": "review_view"}],
            "confirm_catalog_review": True,
        }
        page = pilot.get("object-catalog?search=PILOT.review_&limit=1")
        assert page["total"] == 4
        assert pilot.get("object-catalog?schema=pilot")["total"] >= 4
        assert pilot.get("object-catalog?schema=pilot&search=review_")["total"] == 4
        assert pilot.get("object-catalog?schema=missing&search=review_")["total"] == 0
        tables = pilot.get("object-catalog?schema=pilot&search=review_&kind=table&limit=1&offset=1")
        assert tables["total"] == 2
        assert [row["object_name"] for row in tables["items"]] == ["review_spare"]
        views = pilot.get("object-catalog?schema=pilot&search=review_&kind=view")
        assert views["total"] == 1
        assert views["items"][0]["object_name"] == "review_view"
        assert pilot.get("object-catalog?search=review_&kind=materialized_view")["total"] == 0
        with pilot.as_role("owner") as headers:
            assert (
                client.get("/api/admin/object-catalog?kind=unknown", headers=headers).status_code
                == 422
            )
        assert [
            row["object_name"]
            for row in pilot.get("object-catalog?search=pilot.review_&limit=1&offset=3")["items"]
        ] == ["review_view"]
        assert page["items"][0]["direct_grant_state"] == "review_required"
        assert (
            pilot.get("object-catalog?search=review_foreign")["items"][0]["direct_grant_state"]
            == "unsupported"
        )
        assert pilot.get("object-catalog?search=%25")["total"] == 0
        assert (
            pilot.post(route, payload, status=422).json()["error"]["code"]
            == "catalog_review_required"
        )
        assert pilot.post(route, {**payload, "confirm_catalog_review": "true"}, status=422)
        approvals = pilot.get("approvals")["total"]
        context = {**scope, "chat_type": "p2p", "sender_open_id": subject}
        query = "SELECT id FROM pilot.review_candidate"
        pilot.execute(
            query, context=context, token=token["token"], expected=403, code="object_not_granted"
        )

        def registered():
            return management.execute("""
                SELECT schema, object_name FROM gateway.approved_objects
                WHERE starts_with(object_name, 'review_') ORDER BY schema, object_name
            """).fetchall()

        for schema, name in (
            ("pilot", "review_foreign"),
            ("public", "review_hidden"),
            ("pg_catalog", "review_system"),
            ("pilot", "review_missing"),
        ):
            pilot.post(
                route,
                {**reviewed, "objects": [candidate, {"schema": schema, "object_name": name}]},
                status=422,
            )
            assert registered() == []
        for action in ("object.registered", "grant.direct_created"):
            management.execute(
                f"ALTER TABLE gateway.audit_events ADD CONSTRAINT review_block "
                f"CHECK (action <> '{action}') NOT VALID"
            )
            try:
                pilot.post(route, reviewed, status=503)
                assert registered() == []
                assert not any(
                    row["subject_id"] == subject for row in pilot.get("permissions")["items"]
                )
            finally:
                management.execute("ALTER TABLE gateway.audit_events DROP CONSTRAINT review_block")
        reviewed_result = pilot.post(route, reviewed).json()
        assert reviewed_result["created"] == 2 and reviewed_result["existing"] == 0
        existing_result = pilot.post(route, payload).json()
        assert existing_result["created"] == 0 and existing_result["existing"] == 1
        assert registered() == [("pilot", "review_candidate"), ("pilot", "review_view")]
        assert pilot.get("approvals")["total"] == approvals
        assert management.execute("""
            SELECT details->>'kind' FROM gateway.audit_events
            WHERE action='object.registered' AND resource='pilot.review_candidate'
        """).fetchall() == [("table",)]
        pilot.execute(query, context=context, token=token["token"])
        pilot.execute("SELECT id FROM pilot.review_view", context=context, token=token["token"])
        management.execute(
            "DELETE FROM gateway.catalog_objects WHERE starts_with(object_name, 'review_')"
        )
        business.execute("DROP VIEW pilot.review_view; DROP TABLE pilot.review_candidate")
        pilot.delete(f"execution-tokens/{token['id']}")


@pytest.mark.integration
def test_invalid_ldap_certificate_fails_closed(env: Environment) -> None:
    with TestClient(
        create_app(replace(env.settings, ldap_ca_file=None)), base_url="http://127.0.0.1:8000"
    ) as client:
        response = client.post(
            "/api/admin/auth/login",
            headers={"Origin": ORIGIN},
            json={"username": env.owner_username, "password": env.owner_password},
        )
        assert response.status_code == 503, response.text
        assert response.json()["error"]["code"] == "directory_unavailable"
        assert not response.cookies


@pytest.mark.integration
def test_plaintext_ldap_login_without_certificate(env: Environment) -> None:
    plaintext_uri = os.environ["GATEWAY_TEST_LDAP_PLAINTEXT_URI"]
    assert plaintext_uri.startswith("ldap://127.0.0.1:")
    settings = replace(
        env.settings, ldap_uri=plaintext_uri, ldap_ca_file=None, ldap_allow_plaintext=True
    )
    with TestClient(create_app(settings), base_url="http://127.0.0.1:8000") as client:
        response = client.post(
            "/api/admin/auth/login",
            headers={"Origin": ORIGIN},
            json={"username": env.owner_username, "password": env.owner_password},
        )
        assert response.status_code == 200
        assert "admin_session" in response.cookies


@pytest.mark.integration
def test_production_plaintext_ldap_keeps_https_login_controls(
    env: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    origin = "https://admin.example.invalid"
    plaintext_uri = os.environ["GATEWAY_TEST_LDAP_PLAINTEXT_URI"]
    for key in tuple(os.environ):
        if key.startswith("GATEWAY_"):
            monkeypatch.delenv(key)
    for key, value in env.setup_env.items():
        monkeypatch.setenv(key, value)
    for key, value in {
        "LDAP_URI": plaintext_uri,
        "LDAP_CA_FILE": "",
        "LDAP_ALLOW_PLAINTEXT": "false",
        "LDAP_ALLOW_PLAINTEXT_PRODUCTION": "true",
        "ADMIN_ORIGIN": origin,
        "SECURE_COOKIE": "true",
    }.items():
        monkeypatch.setenv(f"GATEWAY_{key}", value)
    payload = {"username": env.owner_username, "password": env.owner_password}
    settings = Settings.from_env()
    with TestClient(
        create_app(settings), base_url=origin, client=("production-ldap-test", 50000)
    ) as client:
        rejected = client.post("/api/admin/auth/login", headers={"Origin": ORIGIN}, json=payload)
        assert rejected.status_code == 403
        assert rejected.json()["error"]["code"] == "invalid_origin"
        assert not rejected.cookies
        response = client.post("/api/admin/auth/login", headers={"Origin": origin}, json=payload)
        assert response.status_code == 200
        assert "__Host-admin_session" in response.cookies
        assert "; secure" in response.headers["set-cookie"].lower()


def wait_for_catalog(client: TestClient, condition: Callable[[dict[str, Any]], bool]):
    deadline = time.monotonic() + 8
    while True:
        response = client.get("/api/admin/object-catalog", params={"limit": 100})
        assert response.status_code == 200, response.text
        data = response.json()
        if condition(data) or time.monotonic() >= deadline:
            assert condition(data), data
            return data
        time.sleep(0.1)


@pytest.mark.integration
def test_periodic_catalog_preserves_registration_and_last_good_snapshot(env: Environment) -> None:
    settings = replace(env.settings, catalog_sync_interval_seconds=1)
    with (
        psycopg.connect(env.business_owner_dsn, autocommit=True) as business,
        psycopg.connect(env.migration_dsn, autocommit=True) as management,
    ):
        business.execute("CREATE SCHEMA catalog_fixture")
        business.execute('CREATE TABLE catalog_fixture."Mixed.Name" (id integer)')
        business.execute("CREATE MATERIALIZED VIEW catalog_fixture.mv AS SELECT 1 AS value")
        business.execute("CREATE TABLE catalog_fixture.parts (id integer) PARTITION BY RANGE (id)")
        business.execute("CREATE SEQUENCE catalog_fixture.skip_me")
        management.execute(
            "INSERT INTO gateway.approved_objects VALUES ('catalog_fixture', 'missing', 'table')"
        )
        try:

            def find(items: list[dict[str, Any]], schema: str, name: str):
                return next(
                    (r for r in items if (r["schema"], r["object_name"]) == (schema, name)), None
                )

            with management.transaction():
                management.execute("SELECT pg_advisory_xact_lock(740617093)")
                management.execute("UPDATE gateway.catalog_sync_state SET last_attempt_at = NULL")
                with TestClient(create_app(settings)) as client:
                    assert client.get("/api/admin/object-catalog").status_code == 401
                    Pilot(client, env).login(env.owner_username, env.owner_password)
                    assert (
                        find(
                            client.get("/api/admin/object-catalog").json()["items"],
                            "catalog_fixture",
                            "Mixed.Name",
                        )
                        is None
                    )
                    # Keep this worker alive while another process holds the lock.
                    assert find(
                        client.get("/api/admin/objects").json()["items"],
                        "catalog_fixture",
                        "missing",
                    )

            with TestClient(create_app(settings)) as client:
                Pilot(client, env).login(env.owner_username, env.owner_password)
                first = wait_for_catalog(
                    client, lambda d: find(d["items"], "catalog_fixture", "Mixed.Name") is not None
                )
                assert first["sync"]["status"] == "ok" and first["sync"]["last_success_at"]
                assert (
                    client.get("/api/admin/object-catalog", params={"limit": 1}).json()["total"]
                    == first["total"]
                )
                assert find(first["items"], "catalog_fixture", "Mixed.Name") == {
                    "schema": "catalog_fixture",
                    "object_name": "Mixed.Name",
                    "kind": "table",
                    "direct_grant_state": "unsupported",
                    "registered": False,
                    "discovered": True,
                    "usage_count": 0,
                }
                assert find(first["items"], "catalog_fixture", "mv")["kind"] == "materialized_view"
                assert (
                    find(first["items"], "catalog_fixture", "parts")["kind"] == "partitioned_table"
                )
                assert find(first["items"], "catalog_fixture", "missing")["discovered"] is False
                assert find(first["items"], "pilot", "order_summary")["registered"] is True
                assert not any(
                    r["schema"].startswith("pg_")
                    or r["schema"] == "information_schema"
                    or r["object_name"] == "skip_me"
                    for r in first["items"]
                )
                assert (
                    find(
                        client.get("/api/admin/objects").json()["items"],
                        "catalog_fixture",
                        "Mixed.Name",
                    )
                    is None
                )
                business.execute('DROP TABLE catalog_fixture."Mixed.Name"')
                second = wait_for_catalog(
                    client, lambda d: find(d["items"], "catalog_fixture", "Mixed.Name") is None
                )
                assert second["sync"]["last_success_at"] > first["sync"]["last_success_at"]

            invalid = replace(
                settings,
                execution_dsn=make_conninfo(settings.execution_dsn, dbname="does_not_exist"),
            )
            with TestClient(create_app(invalid)) as client:
                Pilot(client, env).login(env.owner_username, env.owner_password)
                failed = wait_for_catalog(client, lambda d: d["sync"]["status"] == "failed")
                assert failed["items"] == second["items"]
                assert failed["sync"]["last_success_at"] == second["sync"]["last_success_at"]
        finally:
            management.execute(
                "DELETE FROM gateway.approved_objects WHERE schema = 'catalog_fixture'"
            )
            business.execute("DROP SCHEMA catalog_fixture CASCADE")


@pytest.mark.integration
def test_catalog_schema_exclusions_apply_to_snapshot_and_scan(env: Environment) -> None:
    settings_path = "/api/admin/object-catalog/settings"
    defaults = {"excluded_schemas": ["public", "staging"], "excluded_prefixes": ["dev_"]}
    with (
        psycopg.connect(env.business_owner_dsn, autocommit=True) as business,
        psycopg.connect(env.migration_dsn, autocommit=True) as management,
    ):
        business.execute(
            "CREATE SCHEMA dev_catalog_rule; CREATE TABLE dev_catalog_rule.sample (id int)"
        )
        business.execute(
            "CREATE SCHEMA devXcatalog_rule; CREATE TABLE devXcatalog_rule.sample (id int)"
        )
        business.execute("CREATE SCHEMA staging; CREATE TABLE staging.sample (id int)")
        business.execute("CREATE TABLE public.catalog_rule_fixture (id int)")
        management.execute("UPDATE gateway.catalog_sync_state SET last_attempt_at=NULL")
        try:
            with TestClient(create_app(env.settings)) as client:
                assert client.get(settings_path).status_code == 401
                pilot = Pilot(client, env)
                owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
                pilot.owner_csrf = owner["csrf_token"]
                initial = client.get(settings_path)
                assert initial.status_code == 200, initial.text
                assert initial.json() == {**defaults, "updated_at": None}
                with psycopg.connect(env.settings.management_dsn) as conn:
                    assert conn.execute(
                        "UPDATE gateway.settings SET revision=revision WHERE id=1 "
                        "RETURNING updated_at"
                    ).fetchone() == (None,)
                view = wait_for_catalog(
                    client, lambda d: any(r["schema"] == "devxcatalog_rule" for r in d["items"])
                )
                assert not {"public", "staging", "dev_catalog_rule"}.intersection(
                    r["schema"] for r in view["items"]
                )
                assert management.execute("""
                    SELECT count(*) FROM gateway.catalog_objects
                    WHERE schema IN ('public', 'staging', 'dev_catalog_rule')
                    """).fetchone() == (0,)
                assert (
                    client.patch(
                        settings_path, headers={"Origin": ORIGIN}, json=defaults
                    ).status_code
                    == 403
                )

                with pilot.as_role("owner") as headers:
                    bad = client.patch(
                        settings_path, headers=headers, json={**defaults, "excluded_prefixes": [""]}
                    )
                    assert bad.status_code == 422
                    # Prevent background scans to verify the filtering is immediate, independent of sync.
                    with management.transaction():
                        management.execute("SELECT pg_advisory_xact_lock(740617093)")
                        updated = {
                            "excluded_schemas": ["pilot", "pilot"],
                            "excluded_prefixes": ["devx"],
                        }
                        saved = client.patch(settings_path, headers=headers, json=updated)
                        assert saved.status_code == 200, saved.text
                        assert saved.json()["excluded_schemas"] == ["pilot"]
                        assert saved.json()["excluded_prefixes"] == ["devx"]
                        assert saved.json()["updated_at"] is not None
                        same = client.patch(settings_path, headers=headers, json=updated)
                        assert same.status_code == 200 and same.json() == saved.json()
                        assert management.execute(
                            "SELECT 1 FROM gateway.catalog_objects WHERE schema='pilot' LIMIT 1"
                        ).fetchone()
                        page = pilot.get("object-catalog")
                        assert page["total"] < view["total"]
                        assert not any(r["schema"] == "pilot" for r in page["items"])
                        assert (
                            client.get(
                                "/api/admin/object-catalog/grants?schema=pilot&object_name=orders",
                                headers=headers,
                            ).status_code
                            == 404
                        )
                        assert any(r["schema"] == "pilot" for r in pilot.get("objects")["items"])
                        events = pilot.get(
                            f"audit-events?request_id={saved.headers['x-request-id']}"
                        )["items"]
                        assert [e["action"] for e in events] == ["catalog.settings_updated"]
                        detail = pilot.get(f"audit-events/{events[0]['id']}")["details"]
                        assert detail == {
                            "before": defaults,
                            "after": {key: saved.json()[key] for key in defaults},
                        }

                resynced = wait_for_catalog(
                    client, lambda d: any(r["schema"] == "dev_catalog_rule" for r in d["items"])
                )
                assert resynced["sync"]["last_success_at"] > view["sync"]["last_success_at"]
                assert (
                    management.execute(
                        "SELECT 1 FROM gateway.catalog_objects WHERE schema='pilot'"
                    ).fetchone()
                    is None
                )
                with TestClient(create_app(env.settings)) as second:
                    Pilot(second, env).login(env.owner_username, env.owner_password)
                    assert second.get(settings_path).json() == saved.json()
        finally:
            management.execute("""
                UPDATE gateway.settings SET excluded_schemas=ARRAY['public','staging'],
                    excluded_prefixes=ARRAY['dev_'], revision=revision+1 WHERE id=1
                """)
            business.execute(
                "DROP SCHEMA dev_catalog_rule CASCADE; DROP SCHEMA devxcatalog_rule CASCADE; DROP SCHEMA staging CASCADE; DROP TABLE public.catalog_rule_fixture"
            )


@pytest.mark.integration
def test_manual_revoke_keeps_registry_removal_audit_when_concurrent(env: Environment) -> None:
    entry_id = "e" * 32
    # This fixture is not testing the shared peer's login rate limit.
    with (
        psycopg.connect(env.migration_dsn) as conn,
        TestClient(create_app(env.settings), client=("127.0.0.3", 50000)) as client,
    ):
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        conn.execute("SET search_path = gateway, pg_catalog")
        conn.execute("INSERT INTO feishu_subjects VALUES ('person', 'revoke-race', 'Fixture')")
        conn.execute("INSERT INTO approved_objects VALUES ('registry_fixture', 'race', 'table')")
        conn.execute(
            """
            INSERT INTO object_grants
              (id, subject_type, subject_id, schema, object_name)
            VALUES (%s, 'person', 'revoke-race', 'registry_fixture', 'race')
            """,
            (entry_id,),
        )
        conn.commit()
        try:
            conn.execute(
                "DELETE FROM approved_objects WHERE schema='registry_fixture' AND object_name='race'"
            )
            expected = conn.execute(
                "SELECT revoked_at FROM object_grants WHERE id=%s", (entry_id,)
            ).fetchone()
            assert expected is not None and expected[0] is not None
            with ThreadPoolExecutor(max_workers=1) as pool:
                request = pool.submit(pilot.delete, f"object-grants/{entry_id}")
                try:
                    deadline = time.monotonic() + 3
                    while time.monotonic() < deadline:
                        waiting = conn.execute("""
                            SELECT EXISTS (
                              SELECT FROM pg_locks
                              WHERE NOT granted AND pg_backend_pid() = ANY(pg_blocking_pids(pid))
                            )
                            """).fetchone()
                        if waiting == (True,):
                            break
                        time.sleep(0.02)
                    else:
                        pytest.fail("manual revocation did not wait for the registry removal")
                finally:
                    conn.commit()
                request.result(timeout=5)
            assert (
                conn.execute(
                    "SELECT revoked_at FROM object_grants WHERE id=%s", (entry_id,)
                ).fetchone()
                == expected
            )
            assert conn.execute(
                "SELECT details->>'reason' FROM audit_events WHERE action='grant.revoked' AND resource=%s",
                (entry_id,),
            ).fetchall() == [("object_unregistered",)]
        finally:
            conn.rollback()
            conn.execute("DELETE FROM audit_events WHERE resource=%s", (entry_id,))
            conn.execute("DELETE FROM object_grants WHERE id=%s", (entry_id,))
            conn.execute(
                "DELETE FROM approved_objects WHERE schema='registry_fixture' AND object_name='race'"
            )
            conn.execute("DELETE FROM feishu_subjects WHERE subject_id='revoke-race'")


@pytest.mark.integration
def test_oa_route_requires_agent_authentication(env: Environment) -> None:
    app = create_app(env.settings)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        body = {
            "feishu_context": {
                "app_id": "cli_oa_fixture",
                "chat_type": "group",
                "chat_id": "oc_oa_fixture",
                "sender_open_id": "ou_00000000000000000000000000000001",
                "message_id": "om_fixture",
            },
            "objects": [{"schema": "pilot", "object_name": "orders"}],
            "reason": "Fixture reason",
        }
        response = client.post("/api/agent/approvals", json=body)
        assert response.status_code == 401, response.text


@pytest.mark.integration
def test_admin_approval_uses_registered_person_for_oa(
    env: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = FeishuOASettings(
        "cli_admin_oa_fixture",
        "synthetic-secret",
        "239BD14D-5C03-4EF3-9C90-B55F325614CB",
        "reason",
        "details",
        "object",
    )
    person_open_id = "ou_00000000000000000000000000000008"
    person = "on_00000000000000000000000000000008"
    instance = "4FC6DCB3-D83F-4ECC-B8E1-CC9B6CE64A8A"

    class StubOA(FeishuOAClient):
        remote: dict[str, Any]

        def create(
            self, definition: str, applicant: str, uuid: str, form: list[dict[str, Any]]
        ) -> str:
            assert applicant == person_open_id
            assert form[0]["value"] == f"授权主体（个人）：{person}\n申请原因：OA admin fixture"
            self.remote = {
                "approval_code": definition,
                "open_id": applicant,
                "uuid": uuid,
                "form": json.dumps(form),
                "status": "APPROVED",
                "instance_code": instance,
            }
            return instance

        def get(self, instance_or_uuid: str) -> dict[str, Any]:
            assert instance_or_uuid == instance
            return self.remote

    async def manual_worker(*args: Any) -> None:
        pass

    monkeypatch.setattr(oa_approvals, "run", manual_worker)
    app = create_app(replace(env.settings, feishu_oa=config))
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.14", 50000)) as client:
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        scope = {"app_id": config.app_id}
        pilot.post(
            "feishu-subjects", {"subject_type": "person", "subject_id": person, "name": "OA person"}
        )
        with psycopg.connect(env.migration_dsn) as conn:
            conn.execute(
                "INSERT INTO gateway.feishu_user_mapping (app_id,open_id,union_id) "
                "VALUES (%s,%s,%s)",
                (config.app_id, person_open_id, person),
            )
        group = {"subject_type": "group", "subject_id": "oc_admin_oa_fixture"}
        pilot.post("feishu-subjects", {**group, "name": "OA group"})
        payload = {
            **scope,
            "subject_type": "person",
            "subject_id": person,
            "objects": [{"schema": "pilot", "object_name": "orders"}],
            "reason": "OA admin fixture",
        }
        pilot.post("approvals", {**payload, "tenant_key": "other_tenant"}, status=422)
        created = pilot.post("approvals", payload)
        row = created.json()
        entry_id = row["id"]
        queued_at = row["updated_at"]
        assert queued_at is not None
        assert row["requested_by"] == owner["id"]
        assert "tenant_key" not in row
        with psycopg.connect(env.migration_dsn) as conn:
            assert conn.execute(
                "SELECT tenant_key FROM gateway.approvals WHERE id=%s", (entry_id,)
            ).fetchone() == (env.settings.feishu_tenant_key,)
        assert row["oa_status"] == "queued" and row["oa_applicant_open_id"] == person_open_id
        assert row["status"] == "pending" and row["oa_instance_code"] is None
        listing_url = f"approvals?subject_id={person}"
        assert [row["id"] for row in pilot.get(listing_url + "&view=pending")["items"]] == [
            entry_id
        ]
        assert pilot.get(listing_url + "&view=synced")["total"] == 0
        assert pilot.get(listing_url + "&view=sync_error")["total"] == 0
        audits = pilot.get(f"audit-events?request_id={created.headers['x-request-id']}")["items"]
        assert [(event["action"], event["actor"], event["resource"]) for event in audits] == [
            ("oa.requested", f"administrator:{owner['id']}", entry_id)
        ]
        assert (
            pilot.post(
                f"approvals/{entry_id}/decisions",
                {"decision": "approved", "reason": "Bypass"},
                status=409,
            ).json()["error"]["code"]
            == "oa_decision_required"
        )
        before = pilot.get("approvals")["total"]
        invalid = {
            "subject_type": "person",
            "subject_id": "legacy_no_open_id",
            "name": "Legacy person",
        }
        pilot.post("feishu-subjects", invalid)
        for body, status, code in (
            ({**payload, "subject_id": "ou_00000000000000000000000000000009"}, 404, "not_found"),
            ({**payload, "subject_id": invalid["subject_id"]}, 422, "invalid_oa_applicant"),
            ({**payload, "app_id": "wrong_app"}, 403, "oa_scope_not_enabled"),
            ({**payload, **group}, 422, "oa_group_requires_agent"),
            ({**payload, "oa_applicant_open_id": "override"}, 422, "invalid_request"),
            (
                {**payload, "objects": [{"schema": "pilot", "object_name": "not_registered"}]},
                422,
                "unregistered_object",
            ),
        ):
            assert pilot.post("approvals", body, status=status).json()["error"]["code"] == code
        with psycopg.connect(env.migration_dsn, autocommit=True) as management:
            management.execute(
                "ALTER TABLE gateway.audit_events ADD CONSTRAINT test_oa_admin_audit_unavailable "
                "CHECK (action <> 'oa.requested') NOT VALID"
            )
            try:
                failed = pilot.post("approvals", payload, status=503)
                assert failed.json()["error"]["code"] == "management_unavailable"
            finally:
                management.execute(
                    "ALTER TABLE gateway.audit_events DROP CONSTRAINT test_oa_admin_audit_unavailable"
                )
        assert pilot.get("approvals")["total"] == before
        agent = pilot.post(
            "execution-tokens", {**scope, "name": "Admin OA fixture", "expires_in_days": 1}
        ).json()["token"]
        assert (
            client.get(
                f"/api/agent/approvals/{entry_id}", headers={"Authorization": f"Bearer {agent}"}
            ).status_code
            == 404
        )
        context = {
            **scope,
            "chat_type": "p2p",
            "chat_id": "oc_admin_p2p",
            "sender_open_id": person_open_id,
        }
        pilot.execute(context=context, token=agent, expected=403, code="object_not_granted")
        remote = StubOA(config)
        assert oa_approvals.advance(app.state.services, remote)
        row = pilot.get(f"approvals/{entry_id}")
        assert row["oa_status"] == "pending" and row["oa_instance_code"] == instance
        submitted_at = row["updated_at"]
        assert submitted_at > queued_at
        pilot.execute(context=context, token=agent, expected=403, code="object_not_granted")

        def make_due() -> None:
            with psycopg.connect(env.settings.management_dsn) as conn:
                conn.execute(
                    "UPDATE gateway.approvals SET oa_next_attempt_at=now(), updated_at=NULL "
                    "WHERE id=%s",
                    (entry_id,),
                )

        remote.remote["status"] = "PENDING"
        make_due()
        assert oa_approvals.advance(app.state.services, remote)
        assert pilot.get(f"approvals/{entry_id}")["updated_at"] == submitted_at
        remote.remote["status"] = "APPROVED"
        make_due()
        assert oa_approvals.advance(app.state.services, remote)
        row = pilot.get(f"approvals/{entry_id}")
        assert row["oa_status"] == row["status"] == "approved"
        assert row["updated_at"] > submitted_at
        assert pilot.get(listing_url + "&view=pending")["total"] == 0
        listing = pilot.get(listing_url + "&view=synced")["items"]
        assert (
            next(item for item in listing if item["id"] == entry_id)["updated_at"]
            == row["updated_at"]
        )
        pilot.execute(context=context, token=agent)


@pytest.mark.integration
def test_agent_oa_lifecycle(env: Environment, monkeypatch: pytest.MonkeyPatch) -> None:
    config = FeishuOASettings(
        "cli_oa_fixture",
        "synthetic-secret",
        "5E33F525-CA1D-4B10-B658-98C827647701",
        "reason",
        "details",
        "object",
    )
    instance = "169142D4-05AB-47EF-82AD-02DDAD9C6F10"

    class StubOA(FeishuOAClient):
        remote: dict[str, Any]
        creates = 0
        mismatch = False
        fail_once = True

        def create(
            self, definition: str, applicant: str, uuid: str, form: list[dict[str, Any]]
        ) -> str:
            self.creates += 1
            if self.fail_once:
                self.fail_once = False
                self.remote = {
                    "approval_code": definition,
                    "open_id": applicant,
                    "uuid": uuid,
                    "form": json.dumps(form),
                    "status": "PENDING",
                    "instance_code": instance,
                }
                assert form[1]["value"] == [
                    [{"id": "object", "type": "input", "value": "pilot.orders"}]
                ]
                assert "oc_oa_fixture" in form[0]["value"]
                raise FeishuError("oa_unreachable")
            # The first request reached Feishu but its response was lost.
            assert uuid == self.remote["uuid"]
            raise FeishuError("feishu_60012")

        def get(self, instance_or_uuid: str) -> dict[str, Any]:
            assert instance_or_uuid in {self.remote["uuid"], instance}
            # Feishu can return the same UUID in upper case.
            result = {**self.remote, "uuid": self.remote["uuid"].upper()}
            return {**result, "form": "[]"} if self.mismatch else result

    async def manual_worker(*args: Any) -> None:
        pass

    monkeypatch.setattr(oa_approvals, "run", manual_worker)
    app = create_app(replace(env.settings, feishu_oa=config))
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.13", 50000)) as client:
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        token_body = {
            "name": "OA fixture",
            "app_id": config.app_id,
            "expires_in_days": 1,
        }
        pilot.agent_token = pilot.post("execution-tokens", token_body).json()["token"]
        wrong_app_token = pilot.post(
            "execution-tokens", {**token_body, "app_id": "wrong_app"}
        ).json()["token"]
        same_scope = pilot.post("execution-tokens", token_body).json()["token"]
        headers = {"Authorization": f"Bearer {pilot.agent_token}"}
        scope = {"app_id": config.app_id}
        group = {"subject_type": "group", "subject_id": "oc_oa_fixture", "name": "OA fixture"}
        pilot.post("feishu-subjects", group)
        context = {
            **scope,
            "chat_type": "group",
            "chat_id": group["subject_id"],
            "sender_open_id": "ou_00000000000000000000000000000001",
            "message_id": "om_oa_fixture",
        }
        body: dict[str, Any] = {
            "feishu_context": context,
            "reason": "OA fixture reason",
            "objects": [{"schema": "pilot", "object_name": "orders"}],
        }
        path = "/api/agent/approvals"
        assert (
            client.post(
                path, json=body, headers={"Authorization": f"Bearer {wrong_app_token}"}
            ).json()["error"]["code"]
            == "source_scope_mismatch"
        )
        unauthorized_app = {**body, "feishu_context": {**context, "app_id": "wrong_app"}}
        disabled = client.post(
            path, json=unauthorized_app, headers={"Authorization": f"Bearer {wrong_app_token}"}
        )
        assert (
            disabled.status_code == 403
            and disabled.json()["error"]["code"] == "oa_scope_not_enabled"
        )
        unknown_subject = {**body, "feishu_context": {**context, "chat_id": "oc_unregistered"}}
        assert client.post(path, json=unknown_subject, headers=headers).status_code == 404
        unknown_object = {**body, "objects": [{"schema": "pilot", "object_name": "unregistered"}]}
        assert client.post(path, json=unknown_object, headers=headers).status_code == 422
        rejected_source = client.post(
            path, json={**body, "data_source_id": env.settings.source_id}, headers=headers
        )
        assert rejected_source.status_code == 422
        assert rejected_source.json()["error"]["code"] == "invalid_request"
        response = client.post(path, json=body, headers=headers)
        assert response.status_code == 202, response.text
        initial = response.json()
        entry_id = initial["id"]
        assert initial["oa_status"] == "queued" and initial["status"] == "pending"
        legacy = {**body, "feishu_context": {**context, "tenant_key": "other_tenant"}}
        denied = client.post(path, json=legacy, headers=headers)
        assert denied.status_code == 422 and denied.json()["error"]["code"] == "invalid_request"
        assert (
            client.post(path, json={**body, "reason": "Different"}, headers=headers).status_code
            == 409
        )
        path += f"/{entry_id}"
        assert (
            client.get(path, headers={"Authorization": f"Bearer {wrong_app_token}"}).status_code
            == 404
        )
        assert (
            client.get(path, headers={"Authorization": f"Bearer {same_scope}"}).status_code == 404
        )
        admin = pilot.get(f"approvals/{entry_id}")
        assert (
            admin["requested_by"] is None
            and admin["oa_applicant_open_id"] == context["sender_open_id"]
        )
        assert any(
            item["id"] == entry_id and item["oa_status"] == "queued"
            for item in pilot.get("approvals")["items"]
        )
        manual = pilot.post(
            f"approvals/{entry_id}/decisions",
            {"decision": "approved", "reason": "Bypass"},
            status=409,
        )
        assert manual.json()["error"]["code"] == "oa_decision_required"
        pilot.execute(context=context, expected=403)
        fake = StubOA(config)

        def due(identifier: str = entry_id) -> None:
            with psycopg.connect(env.migration_dsn) as conn:
                conn.execute(
                    "UPDATE gateway.approvals SET oa_next_attempt_at = now() WHERE id = %s",
                    (identifier,),
                )

        def status() -> dict[str, Any]:
            response = client.get(path, headers=headers)
            assert response.status_code == 200, response.text
            return response.json()

        with psycopg.connect(env.migration_dsn) as conn:
            conn.execute(
                "UPDATE gateway.approvals SET tenant_key='other_tenant' WHERE id=%s", (entry_id,)
            )
        assert not oa_approvals.advance(app.state.services, fake)
        assert client.get(path, headers=headers).status_code == 404
        assert pilot.get(f"approvals/{entry_id}")["status"] == "pending"
        with psycopg.connect(env.migration_dsn) as conn:
            conn.execute(
                "UPDATE gateway.approvals SET tenant_key=%s WHERE id=%s",
                (env.settings.feishu_tenant_key, entry_id),
            )
        # Synchronize the fixture with the database clock after restoring its tenant.
        due()
        assert oa_approvals.advance(app.state.services, fake)
        assert status()["oa_error"] == "oa_unreachable"
        assert not oa_approvals.advance(app.state.services, fake)
        due()
        assert oa_approvals.advance(app.state.services, fake)
        assert status()["oa_status"] == "pending" and status()["oa_instance_code"] == instance
        assert not oa_approvals.advance(app.state.services, fake)
        due()
        assert oa_approvals.advance(app.state.services, fake)  # Routine pending poll.
        assert status()["oa_status"] == "pending" and status()["oa_error"] is None
        fake.remote["status"] = "APPROVED"
        fake.mismatch = True
        due()
        assert oa_approvals.advance(app.state.services, fake)
        assert status()["oa_error"] == "oa_instance_mismatch"
        pilot.execute(context=context, expected=403)
        fake.mismatch = False
        due()
        with psycopg.connect(env.migration_dsn, autocommit=True) as conn:
            conn.execute(
                "ALTER TABLE gateway.audit_events ADD CONSTRAINT oa_test_audit CHECK (action <> 'oa.approved') NOT VALID"
            )
            try:
                with pytest.raises(DBAPIError):
                    oa_approvals.advance(app.state.services, fake)
                assert status()["status"] == "pending"
                pilot.execute(context=context, expected=403)
            finally:
                conn.execute("ALTER TABLE gateway.audit_events DROP CONSTRAINT oa_test_audit")
        due()
        assert oa_approvals.advance(app.state.services, fake)
        assert status()["status"] == status()["oa_status"] == "approved"
        assert status()["oa_error"] is None
        assert fake.creates == 2
        assert not oa_approvals.advance(app.state.services, fake)
        pilot.execute(context=context)
        pilot.execute(context={**context, "chat_type": "p2p"}, expected=403)
        with psycopg.connect(env.settings.management_dsn) as conn:
            assert conn.execute(
                "SELECT count(*) FROM gateway.object_grants WHERE approval_id = %s", (entry_id,)
            ).fetchone() == (1,)
            assert conn.execute(
                "SELECT count(*) FROM gateway.audit_events WHERE resource = %s AND action = 'oa.approved'",
                (entry_id,),
            ).fetchone() == (1,)

        # Another pending record may never grant when Feishu rejects or removes a request.
        person_id = context["sender_open_id"]
        pilot.post(
            "feishu-subjects",
            {"subject_type": "person", "subject_id": person_id, "name": "OA fixture person"},
        )
        person_context = {**context, "chat_type": "p2p", "message_id": "om_oa_person"}
        second = client.post(
            "/api/agent/approvals", json={**body, "feishu_context": person_context}, headers=headers
        )
        assert second.status_code == 202, second.text
        second_id = second.json()["id"]
        assert second.json()["subject_id"] == person_id

        class RejectedOA(FeishuOAClient):
            remote: dict[str, Any]
            instance_code = "369142D4-05AB-47EF-82AD-02DDAD9C6F11"

            def create(
                self, definition: str, applicant: str, uuid: str, form: list[dict[str, Any]]
            ) -> str:
                self.remote = {
                    "approval_code": definition,
                    "open_id": applicant,
                    "uuid": uuid,
                    "form": json.dumps(form),
                    "status": "REJECTED",
                    "instance_code": self.instance_code,
                }
                return self.instance_code

            def get(self, instance_or_uuid: str) -> dict[str, Any]:
                return self.remote

        rejected = RejectedOA(config)
        assert oa_approvals.advance(app.state.services, rejected)
        due(second_id)
        assert oa_approvals.advance(app.state.services, rejected)
        assert (
            client.get(f"/api/agent/approvals/{second_id}", headers=headers).json()["oa_status"]
            == "rejected"
        )
        pilot.execute(context=person_context, expected=403)

        # If an object leaves the registry while the OA instance is pending, fail closed.
        with psycopg.connect(env.migration_dsn) as conn:
            conn.execute(
                "INSERT INTO gateway.approved_objects VALUES ('pilot', 'oa_stale', 'table')"
            )
        stale = {
            **body,
            "feishu_context": {**context, "message_id": "om_oa_stale"},
            "objects": [{"schema": "pilot", "object_name": "oa_stale"}],
        }
        third = client.post("/api/agent/approvals", json=stale, headers=headers)
        assert third.status_code == 202, third.text
        third_id = third.json()["id"]
        rejected.instance_code = "469142D4-05AB-47EF-82AD-02DDAD9C6F12"
        assert oa_approvals.advance(app.state.services, rejected)
        with psycopg.connect(env.migration_dsn) as conn:
            conn.execute(
                "DELETE FROM gateway.approved_objects WHERE schema='pilot' AND object_name='oa_stale'"
            )
        rejected.remote["status"] = "APPROVED"
        due(third_id)
        assert oa_approvals.advance(app.state.services, rejected)
        third_status = client.get(f"/api/agent/approvals/{third_id}", headers=headers).json()
        assert third_status["oa_status"] == "blocked" and third_status["status"] == "rejected"
        assert third_status["oa_error"] == "unregistered_object"
        with psycopg.connect(env.settings.management_dsn) as conn:
            assert conn.execute(
                "SELECT count(*) FROM gateway.object_grants WHERE approval_id=%s", (third_id,)
            ).fetchone() == (0,)


@pytest.mark.integration
def test_feishu_subject_creation_time_migration_backfills_only_registration_audits(
    env: Environment,
) -> None:
    migration = (
        Path(__file__).resolve().parents[1] / "migrations" / "018_feishu_subject_created_at.sql"
    )
    with psycopg.connect(env.migration_dsn) as conn:
        # Recreate the pre-018 subject table shape using the real database, then roll back.
        conn.execute("DROP TRIGGER IF EXISTS stamp_created_at ON gateway.feishu_subjects")
        conn.execute("ALTER TABLE gateway.feishu_subjects DROP COLUMN IF EXISTS created_at")
        conn.execute("DROP FUNCTION IF EXISTS gateway.stamp_feishu_subject_created_at()")
        previous = conn.execute("""
            INSERT INTO gateway.feishu_subjects (subject_type, subject_id, name)
            VALUES ('group', 'historical-shared', 'Old group'),
                   ('person', 'historical-shared', 'Old person'),
                   ('person', 'historical-no-audit', 'No evidence')
            RETURNING subject_type, subject_id, updated_at
            """).fetchall()
        updated_at = {(kind, subject_id): stamp for kind, subject_id, stamp in previous}
        conn.execute("""
            INSERT INTO gateway.audit_events (actor, action, resource, details, created_at)
            VALUES ('fixture', 'feishu_subject.created', 'historical-shared',
                    '{"subject_type":"group"}', '2020-03-04T05:06:07Z'),
                   ('fixture', 'feishu_subject.created', 'historical-shared',
                    '{"subject_type":"group"}', '2020-04-05T06:07:08Z'),
                   ('fixture', 'feishu_subject.created', 'historical-shared',
                    '{}', '2020-01-02T03:04:05Z'),
                   ('fixture', 'feishu_subject.updated', 'historical-shared',
                    '{"subject_type":"person"}', '2020-02-03T04:05:06Z')
            """)

        conn.execute(migration.read_text(encoding="utf-8"))

        rows = conn.execute("""
            SELECT subject_type, subject_id, created_at, updated_at FROM gateway.feishu_subjects
            WHERE subject_id IN ('historical-shared', 'historical-no-audit')
            ORDER BY subject_type, subject_id
            """).fetchall()
        assert rows == [
            (
                "group",
                "historical-shared",
                datetime.fromisoformat("2020-03-04T05:06:07+00:00"),
                updated_at["group", "historical-shared"],
            ),
            ("person", "historical-no-audit", None, updated_at["person", "historical-no-audit"]),
            ("person", "historical-shared", None, updated_at["person", "historical-shared"]),
        ]
        conn.rollback()


@pytest.mark.integration
def test_feishu_subject_registration_time_and_search(env: Environment) -> None:
    route = "/api/admin/feishu-subjects"
    with TestClient(create_app(env.settings), client=("127.0.0.19", 50000)) as client:
        assert client.get(route, params={"search": "subjectkeyword"}).status_code == 401
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        for subject_type, subject_id, name in (
            ("group", "oc_subjectkeyword_a", "A 100%_subjectkeyword"),
            ("person", "ou_subjectkeyword_b", "B 100XXsubjectkeyword"),
            ("person", "ou_subjectkeyword_c", "C SubjectKeyword"),
            ("person", "ou_subject_other", "Not a match"),
        ):
            created = pilot.post(
                "feishu-subjects",
                {"subject_type": subject_type, "subject_id": subject_id, "name": name},
            ).json()
            assert created["created_at"] is not None

        with pilot.as_role("owner") as headers:

            def search(term: str, **filters: str | int) -> dict[str, Any]:
                response = client.get(route, headers=headers, params={"search": term, **filters})
                assert response.status_code == 200, response.text
                return response.json()

            first = search("  SUBJECTKEYWORD  ", limit=1)
            assert first["total"] == 3 and len(first["items"]) == 1
            group = first["items"][0]
            assert group["subject_id"] == "oc_subjectkeyword_a"
            assert group["created_at"] is not None
            second = search("subjectkeyword", subject_type="person", limit=1, offset=1)
            assert second["total"] == 2
            assert second["items"][0]["subject_id"] == "ou_subjectkeyword_c"
            assert (
                search("  ", subject_type="person")["total"]
                == search("", subject_type="person")["total"]
            )
            assert search("OU_SUBJECTKEYWORD_B")["total"] == 1
            assert search("100%_subjectkeyword")["items"] == [group]
            for invalid in ("x" * 129, "invalid\x00search"):
                assert (
                    client.get(route, headers=headers, params={"search": invalid}).status_code
                    == 422
                )

            group_route = f"{route}/group/{group['subject_id']}"
            forbidden = client.patch(
                group_route, headers=headers, json={"name": "Rename", "created_at": None}
            )
            assert forbidden.status_code == 422
            changed = client.patch(group_route, headers=headers, json={"name": "A Renamed"})
            assert changed.status_code == 200
            assert changed.json()["created_at"] == group["created_at"]
            assert changed.json()["updated_at"] > group["updated_at"]
            assert search("A Renamed")["items"] == [changed.json()]

    with psycopg.connect(env.settings.management_dsn) as conn:
        recorded = conn.execute(
            "SELECT created_at, updated_at FROM gateway.feishu_subjects "
            "WHERE subject_type='group' AND subject_id='oc_subjectkeyword_a'"
        ).fetchone()
        assert recorded is not None and all(recorded)
        assert (
            conn.execute(
                "UPDATE gateway.feishu_subjects SET created_at='2000-01-01 00:00:00+00' "
                "WHERE subject_type='group' AND subject_id='oc_subjectkeyword_a' "
                "RETURNING created_at, updated_at"
            ).fetchone()
            == recorded
        )


@pytest.mark.integration
def test_record_updates_use_database_timestamps_without_relaxing_acl(env: Environment) -> None:
    with TestClient(create_app(env.settings), client=("127.0.0.18", 50000)) as client:
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        administrators = pilot.get("administrators")["items"]
        assert next(row for row in administrators if row["id"] == owner["id"])["updated_at"]

        subject = pilot.post(
            "feishu-subjects",
            {"subject_type": "person", "subject_id": "ou_updated_at", "name": "Before"},
        ).json()
        assert subject["updated_at"] is not None
        path = "/api/admin/feishu-subjects/person/ou_updated_at"
        with pilot.as_role("owner") as headers:
            unchanged = client.patch(path, headers=headers, json={"name": "Before"})
            assert unchanged.status_code == 200
            assert unchanged.json()["updated_at"] == subject["updated_at"]
            changed = client.patch(path, headers=headers, json={"name": "After"})
            assert changed.status_code == 200
            assert changed.json()["updated_at"] > subject["updated_at"]
            forbidden = client.patch(
                path, headers=headers, json={"name": "After", "updated_at": None}
            )
            assert forbidden.status_code == 422

        token = pilot.post(
            "execution-tokens",
            {
                "name": "Timestamps",
                "app_id": "cli_pilot",
                "expires_in_days": 1,
            },
        ).json()
        assert token["updated_at"] is not None
        pilot.delete(f"execution-tokens/{token['id']}")
        listed = pilot.get("execution-tokens")["items"]
        assert (
            next(row for row in listed if row["id"] == token["id"])["updated_at"]
            > token["updated_at"]
        )

    request_id = uuid4().hex
    with psycopg.connect(env.settings.management_dsn, autocommit=True) as conn:
        assert conn.execute(
            "INSERT INTO gateway.sql_requests (request_id, status, updated_at) "
            "VALUES (%s, 'executing', NULL) RETURNING updated_at IS NOT NULL",
            (request_id,),
        ).fetchone() == (True,)
        with pytest.raises(InsufficientPrivilege):
            conn.execute(
                "UPDATE gateway.sql_requests SET updated_at=now() WHERE request_id=%s",
                (request_id,),
            )
        assert conn.execute(
            "UPDATE gateway.sql_requests SET status='failed' WHERE request_id=%s "
            "RETURNING updated_at IS NOT NULL",
            (request_id,),
        ).fetchone() == (True,)
        with pytest.raises(InsufficientPrivilege):
            conn.execute("UPDATE gateway.settings SET updated_at=now() WHERE id=1")
        assert conn.execute(
            "UPDATE gateway.catalog_sync_state SET last_attempt_at=clock_timestamp() WHERE id=1 "
            "RETURNING updated_at IS NOT NULL"
        ).fetchone() == (True,)
        rate_limit_stamp = conn.execute(
            "INSERT INTO gateway.login_rate_limits (bucket, count, expires_at) "
            "VALUES ('updated-at-fixture', 1, now()) RETURNING updated_at"
        ).fetchone()
        assert rate_limit_stamp is not None and rate_limit_stamp[0] is not None
        assert (
            conn.execute(
                "UPDATE gateway.login_rate_limits SET updated_at='2000-01-01 00:00:00+00' "
                "WHERE bucket='updated-at-fixture' RETURNING updated_at"
            ).fetchone()
            == rate_limit_stamp
        )


@pytest.mark.integration
def test_regex_grant_sources_reconcile_all_matching_objects(env: Environment) -> None:
    from gateway.grants.reconciliation import reconcile
    from gateway.grants.service import grant_objects
    from gateway.schemas import ObjectRef

    settings = replace(env.settings, regex_grant_schemas=("pilot",))
    subject = "oc_" + uuid4().hex
    with (
        psycopg.connect(env.migration_dsn, options="-c search_path=gateway") as owner,
        management_pool(settings) as pool,
    ):
        owner.execute("INSERT INTO feishu_subjects VALUES ('group', %s, 'Regex test')", (subject,))
        owner.execute(
            "INSERT INTO catalog_objects VALUES ('pilot', 'orders', 'table') ON CONFLICT DO NOTHING"
        )
        rule_a, rule_b = sorted((uuid4().hex, uuid4().hex))
        for rule in (rule_a, rule_b):
            owner.execute(
                """INSERT INTO regex_grant_rules (id, subject_type, subject_id, app_id, schema, approved_pattern)
                   VALUES (%s, 'group', %s, 'cli_regex_test', 'pilot', 'orders')""",
                (rule, subject),
            )
        owner.execute("""UPDATE catalog_sync_state SET status='ok', last_success_at=now(),
                   attempted_rules_revision=(SELECT revision FROM settings)""")
        owner.commit()
        engine = management_engine(pool)

        def grants() -> tuple[int, int]:
            return owner.execute(
                """SELECT count(*) FILTER (WHERE revoked_at IS NULL),
                          (SELECT count(*) FROM regex_grant_sources s JOIN regex_grant_rules r
                           ON r.id=s.rule_id WHERE r.subject_id=%s)
                   FROM object_grants WHERE subject_id=%s""",
                (subject, subject),
            ).fetchone()  # type: ignore[return-value]

        try:
            with Session(engine) as session, session.begin():
                reconcile(session, settings)
            assert grants() == (1, 2)
            grant_id = owner.execute(
                "SELECT id FROM object_grants WHERE subject_id=%s AND revoked_at IS NULL",
                (subject,),
            ).fetchone()
            owner.execute(
                "UPDATE regex_grant_rules SET approved_pattern='no_match_fixture', generation=2 WHERE id=%s",
                (rule_b,),
            )
            owner.commit()
            with Session(engine) as session, session.begin():
                reconcile(session, settings)
            assert grants() == (1, 1)
            owner.execute(
                """UPDATE regex_grant_rules SET generation=3,
                approved_pattern=CASE WHEN id=%s THEN 'orders' ELSE 'no_match_fixture' END
                WHERE id IN (%s, %s)""",
                (rule_b, rule_a, rule_b),
            )
            owner.commit()
            with Session(engine) as session, session.begin():
                reconcile(session, settings)
            assert grants() == (1, 1)
            assert (
                owner.execute(
                    "SELECT id FROM object_grants WHERE subject_id=%s AND revoked_at IS NULL",
                    (subject,),
                ).fetchone()
                == grant_id
            )
            owner.execute(
                "UPDATE regex_grant_rules SET approved_pattern='orders', generation=4 WHERE id=%s",
                (rule_a,),
            )
            owner.commit()
            with Session(engine) as session, session.begin():
                reconcile(session, settings)
            assert grants() == (1, 2)
            owner.execute("DELETE FROM regex_grant_sources WHERE rule_id=%s", (rule_b,))
            owner.execute("UPDATE catalog_sync_state SET last_success_at=now()")
            owner.commit()
            assert grants() == (1, 1)
            with Session(engine) as session, session.begin():
                reconcile(session, settings)
            assert grants() == (1, 2)  # A future successful scan repairs missing sources.
            owner.execute("UPDATE catalog_sync_state SET status='failed'")
            owner.commit()
            with Session(engine) as session, session.begin():
                reconcile(session, replace(settings, regex_grant_schemas=()))
            assert grants() == (0, 0)  # Explicit scope shrink must work without discovery.
            owner.execute("UPDATE catalog_sync_state SET status='ok', last_success_at=now()")
            owner.commit()
            with Session(engine) as session, session.begin():
                reconcile(session, settings)
            assert grants() == (1, 2)
            with Session(engine) as session, session.begin():
                changes = grant_objects(
                    session,
                    subject_type="group",
                    subject_id=subject,
                    refs=[ObjectRef(schema="pilot", object_name="orders")],
                    approval_id=None,
                )
                assert changes.created == [] and len(changes.attached) == 1
            owner.execute(
                "UPDATE object_grants SET revoked_at=now(), explicitly_revoked=true "
                "WHERE subject_id=%s AND revoked_at IS NULL",
                (subject,),
            )
            owner.execute(
                "UPDATE regex_grant_rules SET last_snapshot_at=NULL WHERE subject_id=%s", (subject,)
            )
            owner.commit()
            assert grants() == (0, 2)
            with Session(engine) as session, session.begin():
                reconcile(session, settings)
            assert grants() == (1, 2)  # A successful scan reauthorizes every matching object.
        finally:
            engine.dispose()
            owner.execute("DELETE FROM regex_grant_rules WHERE subject_id=%s", (subject,))
            owner.execute("DELETE FROM object_grants WHERE subject_id=%s", (subject,))
            owner.execute("DELETE FROM feishu_subjects WHERE subject_id=%s", (subject,))


@pytest.mark.integration
def test_regex_rule_oa_activates_existing_and_future_objects(
    env: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gateway.approvals import regex_oa

    oa = FeishuOASettings("cli_regex_oa", "fixture", str(uuid4()), "r", "d", "o")
    applicant = "ou_" + uuid4().hex
    settings = replace(
        env.settings,
        feishu_oa=oa,
        regex_grant_oa_enabled=True,
        regex_grant_schemas=("pilot",),
        catalog_sync_interval_seconds=1,
    )
    group = "oc_" + uuid4().hex
    route = f"feishu-subjects/group/{group}/regex-grant-rules"
    pattern = "orders|regex_new_orders"
    body = {"app_id": oa.app_id, "schema": "pilot", "pattern": pattern}

    expected_applicant = applicant

    class StubOA(FeishuOAClient):
        remote: dict[str, Any]
        corrupt = True

        def create(
            self, definition: str, applicant: str, uuid: str, form: list[dict[str, Any]]
        ) -> str:
            assert definition == oa.approval_code
            assert applicant == expected_applicant
            assert [widget["id"] for widget in form] == [oa.reason_widget_id, oa.details_widget_id]
            assert form[1]["value"][0][0]["id"] == oa.object_widget_id
            assert "未来" in form[0]["value"] and group in form[0]["value"]
            self.remote = {
                "approval_code": definition,
                "open_id": applicant,
                "uuid": uuid,
                "form": json.dumps(form),
                "status": "APPROVED",
                "instance_code": uuid,
            }
            return uuid

        def get(self, instance_or_uuid: str) -> dict[str, Any]:
            assert instance_or_uuid == self.remote["instance_code"]
            return {**self.remote, "form": "[]"} if self.corrupt else self.remote

    async def no_worker(*_args: Any) -> None:
        pass

    monkeypatch.setattr(regex_oa, "run", no_worker)
    app = create_app(settings)
    with (
        TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.21", 50000)) as client,
        psycopg.connect(env.migration_dsn, autocommit=True) as management,
        psycopg.connect(env.business_owner_dsn, autocommit=True) as business,
    ):
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        pilot.post(
            "feishu-subjects", {"subject_type": "group", "subject_id": group, "name": "Regex group"}
        )
        token = pilot.post(
            "execution-tokens", {"name": "Regex fixture", "app_id": oa.app_id, "expires_in_days": 1}
        ).json()["token"]
        context = {"chat_id": group, "app_id": oa.app_id, "sender_open_id": applicant}
        wait_for_catalog(client, lambda data: data["sync"]["status"] == "ok")
        direct = {"schema": "pilot", "pattern": pattern}
        pilot.post(route, {**direct, "pattern": "(?i)orders"}, status=422)
        pilot.post(route, {**direct, "schema": "public"}, status=422)
        pilot.post(route, body, status=422)
        preview = pilot.post(f"{route}/preview", body, status=200).json()
        assert preview["items"] == [
            {
                "object_name": "orders",
                "kind": "table",
                "state": "will_grant",
                "previously_revoked": False,
            }
        ]
        with pilot.as_role("owner") as headers:
            del headers["X-CSRF-Token"]
            assert (
                client.post(f"/api/admin/{route}", headers=headers, json=direct).status_code == 403
            )
        # A different app, tenant, chat, private chat, or failed request cannot provide a delegate.
        success = pilot.execute(
            ALL_TABLE_METADATA, context={**context, "chat_type": "p2p"}, token=token
        )
        for app_id, tenant_key, chat_id in (
            ("cli_other", settings.feishu_tenant_key, group),
            (oa.app_id, "other_tenant", group),
            (oa.app_id, settings.feishu_tenant_key, "oc_other_group"),
        ):
            management.execute(
                """INSERT INTO gateway.sql_requests
                   (request_id, token_id, app_id, tenant_key, chat_type, chat_id, sender_open_id,
                    status, finished_at)
                   SELECT %s, token_id, %s, %s, 'group', %s, sender_open_id, status, finished_at
                   FROM gateway.sql_requests WHERE request_id=%s""",
                (uuid4().hex, app_id, tenant_key, chat_id, success.headers["x-request-id"]),
            )
        pilot.execute(context=context, token=token, expected=403)
        approval_body = {
            **body,
            "subject_type": "group",
            "subject_id": group,
            "reason": "Test rule",
        }
        pilot.post(
            "regex-approvals", {k: v for k, v in approval_body.items() if k != "app_id"}, status=422
        )
        missing = pilot.post("regex-approvals", approval_body, status=409).json()
        assert missing["error"]["code"] == "regex_oa_group_applicant_unavailable"
        assert pilot.get(route)["items"] == []
        # Querying authorized metadata is allowed even before this rule grants any objects.
        pilot.execute(ALL_TABLE_METADATA, context=context, token=token)
        approval = pilot.post("regex-approvals", approval_body, status=202).json()
        rule = pilot.get(route)["items"][0]
        assert rule["app_id"] == oa.app_id
        assert approval["rule_id"] == rule["id"] and approval["status"] == "pending"
        with pilot.as_role("owner") as headers:
            edit_pending = client.patch(
                f"/api/admin/{route}/{rule['id']}", headers=headers, json={"pattern": "^orders$"}
            )
        assert edit_pending.status_code == 409
        assert edit_pending.json()["error"]["code"] == "regex_rule_change_pending"
        summary = next(
            row for row in pilot.get("regex-approvals")["items"] if row["id"] == approval["id"]
        )
        assert "reason" not in summary and "oa_applicant_open_id" not in summary
        assert summary["subject_name"] == "Regex group"
        assert summary["requested_by"] == owner["id"]
        assert summary["requested_by_name"] == env.owner_username
        detail = pilot.get(f"regex-approvals/{approval['id']}")
        assert detail["pattern"] == pattern and detail["subject_name"] == "Regex group"
        assert detail["requested_by_name"] == env.owner_username
        assert rule["active_pattern"] is None
        newer = "ou_" + uuid4().hex
        pilot.execute(ALL_TABLE_METADATA, context={**context, "sender_open_id": newer}, token=token)
        pilot.execute(context=context, token=token, expected=403)
        stub = StubOA(oa)

        def poll() -> None:
            management.execute(
                "UPDATE gateway.regex_grant_requests SET oa_next_attempt_at=now() WHERE status='pending'"
            )
            assert regex_oa.advance(app.state.services, stub)

        poll()  # The frozen original applicant is used despite the newer execution.
        poll()  # mismatched form
        assert pilot.get(route)["items"][0]["oa_error"] == "oa_instance_mismatch"
        pilot.execute(context=context, token=token, expected=403)
        stub.corrupt = False
        management.execute(
            "UPDATE gateway.catalog_sync_state SET status='ok', last_success_at=now(), "
            "attempted_rules_revision=(SELECT revision FROM gateway.settings)"
        )
        management.execute("""ALTER TABLE gateway.audit_events ADD CONSTRAINT test_regex_audit_failure
                           CHECK (action <> 'grant.regex_source_added') NOT VALID""")
        try:
            with pytest.raises(DBAPIError):
                poll()
            # Inspect the failed generation while the fault is still injected.
            # A concurrent directory refresh may heal it immediately after DROP.
            failed_rule = pilot.get(route)["items"][0]
            assert failed_rule["oa_status"] == "approved"
            assert failed_rule["last_sync_error"] == "regex_reconciliation_failed"
            pilot.execute(context=context, token=token, expected=403)
        finally:
            management.execute(
                "ALTER TABLE gateway.audit_events DROP CONSTRAINT test_regex_audit_failure"
            )
        regex_oa.refresh(app.state.services)
        pilot.execute(context=context, token=token)
        pilot.execute(context={**context, "chat_type": "p2p"}, token=token, expected=403)
        try:
            business.execute("CREATE TABLE pilot.regex_new_orders (id int)")
            business.execute("INSERT INTO pilot.regex_new_orders VALUES (1)")
            business.execute("GRANT SELECT ON pilot.regex_new_orders TO gw_reader")
            grants = f"feishu-subjects/group/{group}/object-grants"
            for _ in range(40):
                if any(
                    row["object_name"] == "regex_new_orders" for row in pilot.get(grants)["items"]
                ):
                    break
                time.sleep(0.1)
            sql = "SELECT id FROM pilot.regex_new_orders"
            pilot.execute(sql, context=context, token=token)
            order_grant = next(
                row
                for row in pilot.get(grants)["items"]
                if row["object_name"] == "regex_new_orders"
            )
            pilot.delete(f"object-grants/{order_grant['id']}")
            for _ in range(40):
                if any(
                    row["object_name"] == "regex_new_orders" for row in pilot.get(grants)["items"]
                ):
                    break
                time.sleep(0.1)
            pilot.execute(sql, context=context, token=token)
            business.execute("ALTER TABLE pilot.regex_new_orders RENAME TO regex_unmatched")
            business.execute("ALTER TABLE pilot.regex_unmatched RENAME TO regex_new_orders")
            agent_headers = {"Authorization": f"Bearer {token}"}
            request_path = "/api/agent/approvals"
            agent_context = {
                **context,
                "chat_type": "group",
                "message_id": "om_" + uuid4().hex,
                "sender_open_id": newer,
            }
            agent_payload: dict[str, Any] = {
                "feishu_context": agent_context,
                "regex": {"schema": "pilot", "pattern": "^orders$"},
                "reason": "Agent rule",
            }
            other_token = pilot.post(
                "execution-tokens",
                {"name": "Other token", "app_id": oa.app_id, "expires_in_days": 1},
            ).json()["token"]
            assert client.post(request_path, json=agent_payload).status_code == 401
            assert (
                client.post(
                    request_path, headers=agent_headers, json={**agent_payload, "subject_id": group}
                ).status_code
                == 422
            )
            response = client.post(request_path, headers=agent_headers, json=agent_payload)
            assert response.status_code == 202, response.text
            agent_job = response.json()
            assert agent_job["subject_id"] == group and agent_job["oa_status"] == "queued"
            assert (
                client.post(request_path, headers=agent_headers, json=agent_payload).json()
                == agent_job
            )
            assert (
                client.post(
                    request_path, headers=agent_headers, json={**agent_payload, "reason": "changed"}
                ).status_code
                == 409
            )
            exact = {key: value for key, value in agent_payload.items() if key != "regex"}
            exact["objects"] = [{"schema": "pilot", "object_name": "orders"}]
            assert (
                client.post(
                    request_path,
                    headers=agent_headers,
                    json={**agent_payload, "objects": exact["objects"]},
                ).status_code
                == 422
            )
            assert client.post(request_path, headers=agent_headers, json=exact).status_code == 409
            status_path = f"{request_path}/{agent_job['id']}"
            assert (
                client.get(
                    status_path, headers={"Authorization": f"Bearer {other_token}"}
                ).status_code
                == 404
            )
            agent_detail = pilot.get(f"regex-approvals/{agent_job['id']}")
            assert agent_detail["oa_applicant_open_id"] == newer
            assert (
                agent_detail["requested_by"] is None and agent_detail["requested_by_name"] is None
            )
            item = f"{route}/{rule['id']}"
            pilot.delete(item)
            pilot.execute(context=context, token=token, expected=403)
            expected_applicant = newer
            poll()
            assert client.get(status_path, headers=agent_headers).json()["oa_status"] == "pending"
            pilot.execute(context=context, token=token, expected=403)
            poll()
            assert client.get(status_path, headers=agent_headers).json()["oa_status"] == "approved"
            pilot.execute(context=context, token=token)
            pilot.delete(f"{route}/{agent_job['rule_id']}")
            pilot.execute(context=context, token=token, expected=403)
            late_request = client.post(
                request_path,
                headers=agent_headers,
                json={
                    **agent_payload,
                    "feishu_context": {
                        **agent_context,
                        "message_id": "om_" + uuid4().hex,
                    },
                },
            ).json()
            poll()
            management.execute(
                "UPDATE gateway.regex_grant_requests SET oa_next_attempt_at=now() WHERE status='pending'"
            )
            late_job = regex_oa.claim(app.state.services, oa.app_id)
            assert late_job is not None and late_job.id == late_request["id"]
            pilot.delete(f"{route}/{late_request['rule_id']}")
            regex_oa.store_outcome(
                app.state.services,
                late_job,
                late_job.oa_instance_code,
                "APPROVED",
                None,
                oa.poll_seconds,
            )
            pilot.execute(context=context, token=token, expected=403)
        finally:
            business.execute("DROP TABLE IF EXISTS pilot.regex_new_orders, pilot.regex_unmatched")

        person = "ou_" + uuid4().hex
        pilot.post(
            "feishu-subjects", {"subject_type": "person", "subject_id": person, "name": "Person"}
        )
        personal_rule = pilot.post(
            "regex-approvals",
            {**approval_body, "subject_type": "person", "subject_id": person},
            status=202,
        ).json()
        assert management.execute(
            """SELECT oa_applicant_open_id, oa_definition_code
               FROM gateway.regex_grant_requests WHERE rule_id=%s""",
            (personal_rule["rule_id"],),
        ).fetchone() == (person, oa.approval_code)
        private_payload = {
            **agent_payload,
            "feishu_context": {
                **agent_context,
                "chat_type": "p2p",
                "sender_open_id": person,
                "message_id": "om_" + uuid4().hex,
            },
        }
        private = client.post(request_path, headers=agent_headers, json=private_payload)
        assert private.status_code == 202, private.text
        assert (private.json()["subject_type"], private.json()["subject_id"]) == ("person", person)
        assert (
            pilot.get(f"regex-approvals/{private.json()['id']}")["oa_applicant_open_id"] == person
        )


@pytest.mark.integration
def test_regex_grant_exclusions_migration_removed_legacy_table(env: Environment) -> None:
    with psycopg.connect(env.migration_dsn) as conn:
        assert conn.execute("SELECT to_regclass('gateway.regex_grant_exclusions')").fetchone() == (
            None,
        )


@pytest.mark.integration
def test_owner_regex_rule_does_not_require_oa(env: Environment) -> None:
    settings = replace(
        env.settings,
        feishu_oa=None,
        regex_grant_oa_enabled=False,
        regex_grant_schemas=("pilot",),
        catalog_sync_interval_seconds=1,
    )
    app = create_app(settings)
    group = "oc_" + uuid4().hex
    route = f"feishu-subjects/group/{group}/regex-grant-rules"
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.22", 50000)) as client:
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        pilot.post(
            "feishu-subjects",
            {"subject_type": "group", "subject_id": group, "name": "Direct regex"},
        )
        token = pilot.post(
            "execution-tokens",
            {"name": "Direct regex", "app_id": "cli_regex_direct", "expires_in_days": 1},
        ).json()["token"]
        context = {"chat_id": group, "app_id": "cli_regex_direct"}
        other = pilot.post(
            "execution-tokens",
            {"name": "Other app", "app_id": "cli_regex_other", "expires_in_days": 1},
        ).json()["token"]
        wait_for_catalog(client, lambda data: data["sync"]["status"] == "ok")
        body = {"schema": "pilot", "pattern": "^orders$"}
        assert (
            pilot.post(f"{route}/preview", body, status=200).json()["items"][0]["state"]
            == "will_grant"
        )
        approver, pilot.approver_cookie = pilot.login(env.approver_username, env.approver_password)
        pilot.approver_csrf = approver["csrf_token"]
        pilot.post(route, body, who="approver", status=403)
        rule = pilot.post(route, body, status=201).json()
        assert rule["app_id"] is None
        # A one-second fixture snapshot can expire between preview and save.
        # Pending activation must converge on the next successful scan, without OA.
        for _ in range(40):
            if rule["active_pattern"] is not None:
                break
            time.sleep(0.1)
            rule = next(item for item in pilot.get(route)["items"] if item["id"] == rule["id"])
        assert rule["active_pattern"] == "^orders$"
        assert pilot.get(f"{route}/{rule['id']}/requests")["total"] == 0
        pilot.execute(context=context, token=token)
        pilot.execute(context={**context, "app_id": "cli_regex_other"}, token=other)
        grant = pilot.get(f"feishu-subjects/group/{group}/object-grants")["items"][0]
        assert pilot.get("approvals?pending=true&subject_id=" + group)["total"] == 0
        assert pilot.get("regex-approvals?subject_type=group&subject_id=" + group)["total"] == 0
        assert pilot.get("gateway-apps?search=definitely_missing_fixture")["total"] == 0
        path = f"/api/admin/object-grants/{grant['id']}/direct-source"
        with pilot.as_role("owner") as headers:
            assert (
                client.delete(
                    path, headers=headers, params={"expected_update": grant["updated_at"]}
                ).status_code
                == 409
            )
            with psycopg.connect(env.migration_dsn) as db:
                db.execute(
                    "UPDATE gateway.object_grants SET manual_source=true WHERE id=%s",
                    (grant["id"],),
                )
            refreshed = pilot.get(f"feishu-subjects/group/{group}/object-grants")["items"][0]
            params = {"expected_update": refreshed["updated_at"]}
            assert client.delete(path, headers=headers, params=params).status_code == 204
            assert client.delete(path, headers=headers, params=params).status_code == 409
        assert pilot.get("permission-changes?subject_type=group&subject_id=" + group)["total"] >= 1
        assert (
            pilot.get("feishu-subjects?subject_type=group&record_id=" + group)["items"][0][
                "active_objects"
            ]
            == 1
        )
        pilot.execute(context=context, token=token)
        pilot.delete(f"object-grants/{grant['id']}")
        for _ in range(40):
            if pilot.get(f"feishu-subjects/group/{group}/object-grants")["items"]:
                break
            time.sleep(0.1)
        pilot.execute(context=context, token=token)
        overlap = pilot.post(route, body, status=201).json()
        pilot.delete(f"{route}/{overlap['id']}")
        assert (
            pilot.post(f"{route}/preview", body, status=200).json()["items"][0]["state"]
            == "effective"
        )
        pilot.execute(context=context, token=token)
        with pilot.as_role("owner") as headers:
            change = client.patch(
                f"/api/admin/{route}/{rule['id']}",
                headers=headers,
                json={"pattern": "^not_present$"},
            )
            assert change.status_code == 200, change.text
            assert change.json()["active_pattern"] == "^not_present$"
        assert pilot.get(f"{route}/{rule['id']}/requests")["total"] == 0
        pilot.execute(context=context, token=token, expected=403)
        pilot.delete(f"{route}/{rule['id']}")
        pilot.execute(context=context, token=token, expected=403)


@pytest.mark.integration
def test_default_management_schema_preserves_unrelated_public_acl(env: Environment) -> None:
    database = "gw_management_public"
    role = "gw_management_app"
    migrator = make_conninfo(env.migration_dsn, dbname=database)
    application = make_conninfo(env.settings.management_dsn, dbname=database)
    with psycopg.connect(migrator) as owner:
        owner.execute("CREATE TABLE public.unrelated (id int)")
        owner.execute("CREATE SEQUENCE public.unrelated_seq")
        owner.execute("GRANT CREATE ON SCHEMA public TO gw_management_app")

    def apply_migrations() -> None:
        migrate(
            migrator,
            expected_database=database,
            app_role=role,
            tenant_key=env.settings.feishu_tenant_key,
        )

    with pytest.raises(ValueError, match="CREATE"):
        apply_migrations()
    with psycopg.connect(migrator) as owner:
        assert owner.execute("SELECT to_regclass('public.schema_migrations')").fetchone() == (None,)
        owner.execute("REVOKE CREATE ON SCHEMA public FROM gw_management_app")
        owner.execute("CREATE TABLE public.schema_migrations (version text PRIMARY KEY)")
    with pytest.raises(ValueError, match="schema_migrations"):
        apply_migrations()
    with psycopg.connect(migrator) as owner:
        assert owner.execute("SELECT count(*) FROM public.schema_migrations").fetchone() == (0,)
        owner.execute("DROP TABLE public.schema_migrations")
    apply_migrations()
    apply_migrations()
    with psycopg.connect(application) as app:
        assert app.execute("""SELECT has_table_privilege('public.unrelated', 'SELECT'),
            has_sequence_privilege('public.unrelated_seq', 'USAGE'),
            has_schema_privilege('public', 'USAGE'), has_schema_privilege('public', 'CREATE'),
            to_regnamespace('gateway') IS NULL""").fetchone() == (False, False, True, False, True)
        assert app.execute("SELECT tenant_key FROM public.tenant_binding").fetchone() == (
            env.settings.feishu_tenant_key,
        )
        assert app.execute("SELECT public.purge_expired_sql_originals()").fetchone() == (None,)
    settings = replace(env.settings, management_dsn=application, management_schema="public")
    with TestClient(create_app(settings)) as client:
        assert client.get("/readyz").json() == {"ok": True}
    pool = management_pool(settings)
    pool.open(wait=True)
    try:
        with management_engine(pool).connect() as conn:
            from gateway.models import Administrator

            assert conn.execute(select(Administrator.id)).all() == []
    finally:
        pool.close()


@pytest.mark.integration
def test_cli_migrates_as_management_app_without_requiring_business_connect_acl(
    env: Environment,
) -> None:
    database = "gw_management_owned"
    role = "gw_management_app"
    owner_dsn = make_conninfo(env.migration_dsn, dbname=database)
    app_dsn = make_conninfo(env.settings.management_dsn, dbname=database)
    env_vars = env.setup_env.copy()
    env_vars.update(GATEWAY_MANAGEMENT_DB_SCHEMA="public", GATEWAY_MANAGEMENT_DB_NAME=database)
    command = [sys.executable, "-m", "gateway.cli", "migrate"]
    with psycopg.connect(owner_dsn) as owner:
        owner.execute("CREATE TABLE public.unrelated (id int)")
    assert subprocess.run(command, env=env_vars).returncode != 0
    with psycopg.connect(owner_dsn) as owner:
        assert owner.execute("SELECT to_regclass('public.schema_migrations')").fetchone() == (None,)
        owner.execute("GRANT CREATE ON SCHEMA public TO gw_management_app")
    connectable = {**env_vars, "GATEWAY_EXECUTION_DB_NAME": "gw_management_public"}
    with psycopg.connect(make_conninfo(app_dsn, dbname="gw_management_public")) as other_db:
        assert other_db.execute("SELECT current_database()").fetchone() == ("gw_management_public",)
    assert subprocess.run(command, env=connectable).returncode == 0
    assert subprocess.run(command, env=env_vars).returncode == 0
    with psycopg.connect(app_dsn, autocommit=True) as app:
        assert app.execute(
            "SELECT tableowner FROM pg_tables WHERE schemaname='public' AND tablename='audit_events'"
        ).fetchone() == (role,)
        with app.transaction(force_rollback=True):
            app.execute("ALTER TABLE public.audit_events ADD COLUMN test_owned integer")
        with pytest.raises(InsufficientPrivilege):
            app.execute("ALTER TABLE public.unrelated ADD COLUMN test_not_owned integer")
        assert app.execute("SELECT tenant_key FROM public.tenant_binding").fetchone() == (
            env.settings.feishu_tenant_key,
        )
    business_db = str(conninfo_to_dict(env.settings.execution_dsn)["dbname"])
    with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
        psycopg.connect(make_conninfo(app_dsn, dbname=business_db)).close()
    with psycopg.connect(env.settings.execution_dsn, autocommit=True) as reader:
        for command_text in (
            "UPDATE pilot.orders SET label = 'fixture'",
            "ALTER TABLE pilot.orders ADD COLUMN blocked int",
        ):
            with pytest.raises(InsufficientPrivilege):
                reader.execute(command_text)
    with TestClient(
        create_app(replace(env.settings, management_dsn=app_dsn, management_schema="public"))
    ) as client:
        assert client.get("/readyz").json() == {"ok": True}


@pytest.mark.integration
def test_shared_personal_authorization(
    database_env: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = database_env
    union_id = "on_fixture_" + uuid4().hex
    primary_app, secondary_app = "cli_shared_fixture_primary", "cli_shared_fixture_secondary"
    primary_id, secondary_id = "ou_shared_fixture_primary", "ou_shared_fixture_secondary"
    secrets_by_app = {primary_app: "primary-fixture", secondary_app: "secondary-fixture"}
    lookups: list[str] = []
    group_lookups: list[str] = []
    users = {primary_id: primary_app, secondary_id: secondary_app}

    class ContactResponse(io.BytesIO):
        code = 200

    def feishu_request(_opener: Any, req: Request, *, timeout: int) -> ContactResponse:
        assert timeout == 8
        assert req.full_url.startswith("https://open.feishu.cn/open-apis/")
        if req.full_url.endswith("/auth/v3/tenant_access_token/internal"):
            assert req.get_method() == "POST" and isinstance(req.data, bytes)
            body = json.loads(req.data)
            assert body["app_secret"] == secrets_by_app[body["app_id"]]
            return ContactResponse(
                json.dumps(
                    {"code": 0, "tenant_access_token": body["app_id"], "expire": 3600}
                ).encode()
            )
        assert req.get_method() == "GET"
        path, _, query = req.full_url.partition("?")
        if "/im/v1/chats/" in path:
            assert not query
            chat_id = path.rsplit("/", 1)[1]
            group_lookups.append(chat_id)
            return ContactResponse(json.dumps({"code": 0, "data": {"name": "共享测试群"}}).encode())
        assert "/contact/v3/users/" in path and query == "user_id_type=open_id"
        open_id = path.rsplit("/", 1)[1]
        lookups.append(open_id)
        if open_id == "ou_no_contact_fixture":
            return ContactResponse(b'{"code":41050}')
        assert req.headers["Authorization"] == f"Bearer {users.get(open_id, primary_app)}"
        return ContactResponse(
            json.dumps(
                {
                    "code": 0,
                    "data": {
                        "user": {
                            "open_id": open_id,
                            "union_id": union_id,
                            "name": "飞书测试人员",
                            "is_cross_tenant": False,
                        }
                    },
                }
            ).encode()
        )

    monkeypatch.setattr(OpenerDirector, "open", feishu_request)
    admin_token = secrets.token_urlsafe(32)
    schema = env.settings.management_schema
    assert schema == "gateway"
    secret_key = Fernet.generate_key().decode()
    with TestClient(
        create_app(replace(env.settings, feishu_app_secret_key=secret_key)),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.19", 50000),
    ) as client:
        pilot = Pilot(client, env)
        tokens = {}
        seed_owner = uuid4().hex
        with psycopg.connect(env.migration_dsn) as db:
            db.execute(
                "INSERT INTO gateway.administrators (id,directory_id,entry_uuid,username,role) "
                "VALUES (%s,'fixture',%s,'shared_fixture','owner')",
                (seed_owner, seed_owner),
            )
            db.execute(
                "INSERT INTO gateway.admin_sessions "
                "(token_hash,administrator_id,csrf_token,expires_at) "
                "VALUES (%s,%s,%s,now()+interval '1 hour')",
                (
                    hashlib.sha256(admin_token.encode()).hexdigest(),
                    seed_owner,
                    hashlib.sha256(
                        hashlib.sha256(f"admin-csrf:{admin_token}".encode()).hexdigest().encode()
                    ).hexdigest(),
                ),
            )
            cipher = Fernet(secret_key)
            for app_id, sid, obj, kind in (
                (primary_app, primary_id, "orders", "table"),
                (secondary_app, secondary_id, "order_summary", "view"),
            ):
                db.execute(
                    "INSERT INTO gateway.gateway_apps "
                    "(app_id,tenant_key,display_name,category,source_id,status,"
                    "enabled_capabilities,created_by,updated_by,app_secret_ciphertext) "
                    "VALUES (%s,%s,%s,'未分类',%s,'enabled',%s,%s,%s,%s)",
                    (
                        app_id,
                        env.settings.feishu_tenant_key,
                        app_id,
                        env.settings.source_id,
                        ["list_tables", "query_sql", "metadata_read"],
                        seed_owner,
                        seed_owner,
                        cipher.encrypt(
                            f"{env.settings.feishu_tenant_key}\0{app_id}\0"
                            f"{secrets_by_app[app_id]}".encode()
                        ),
                    ),
                )
                token = "qgw_" + secrets.token_urlsafe(32)
                tokens[app_id] = token
                db.execute(
                    "INSERT INTO gateway.execution_tokens "
                    "(id,token_hash,name,app_id,created_by,expires_at) "
                    "VALUES (%s,%s,%s,%s,%s,now()+interval '1 hour')",
                    (
                        uuid4().hex,
                        hashlib.sha256(token.encode()).hexdigest(),
                        app_id,
                        app_id,
                        seed_owner,
                    ),
                )
                db.execute(
                    "INSERT INTO gateway.feishu_subjects (subject_type,subject_id,name) "
                    "VALUES ('person',%s,%s)",
                    (sid, sid),
                )
                db.execute(
                    "INSERT INTO gateway.approved_objects (schema,object_name,kind) "
                    "VALUES ('pilot',%s,%s) ON CONFLICT DO NOTHING",
                    (obj, kind),
                )
                db.execute(
                    "INSERT INTO gateway.object_grants (id,subject_type,subject_id,schema,object_name) "
                    "VALUES (%s,'person',%s,'pilot',%s)",
                    (uuid4().hex, sid, obj),
                )

        def context(app_id: str, sid: str) -> dict[str, str]:
            return {
                "app_id": app_id,
                "sender_open_id": sid,
                "chat_id": "oc_shared_fixture",
                "chat_type": "p2p",
                "message_id": "om_shared_fixture",
            }

        canonical = context(primary_app, primary_id)
        alias = context(secondary_app, secondary_id)

        def discover(ctx: dict[str, str]) -> list[Any]:
            response = client.post(
                "/api/sql-authorized-objects",
                json={"feishu_context": ctx},
                headers={"Authorization": f"Bearer {tokens[ctx['app_id']]}"},
            )
            assert response.status_code == 200, response.text
            return [item["object_name"] for item in response.json()["items"]]

        path = f"/api/admin/feishu-subjects/person/{secondary_id}/shared-access"
        assert client.get(path).status_code == 401
        client.cookies.set("admin_session", admin_token)

        def shared_items() -> list[dict[str, Any]]:
            reply = client.get(path)
            assert reply.status_code == 200, reply.text
            return reply.json()["items"]

        def denied_discovery(ctx: dict[str, str], app: str, status: int, code: str) -> None:
            response = client.post(
                "/api/sql-authorized-objects",
                json={"feishu_context": ctx},
                headers={"Authorization": f"Bearer {tokens[app]}"},
            )
            assert response.status_code == status, response.text
            assert response.json()["error"]["code"] == code

        denied_discovery(alias, primary_app, 403, "source_scope_mismatch")
        assert discover({**alias, "chat_type": "group"}) == []
        assert lookups == [secondary_id]
        assert group_lookups == ["oc_shared_fixture"]
        assert shared_items() == []
        denied_discovery(
            {**alias, "sender_open_id": "ou_no_contact_fixture"},
            secondary_app,
            403,
            "feishu_identity_unverified",
        )
        assert shared_items() == []
        with psycopg.connect(env.migration_dsn, autocommit=True) as db:
            assert db.execute(
                "SELECT to_regclass('gateway.shared_personal_principals')"
            ).fetchone() == (None,)
            assert db.execute(
                "SELECT to_regclass('gateway.shared_personal_identities')"
            ).fetchone() == (None,)
            assert db.execute(
                "SELECT to_regclass('gateway.feishu_user_mapping') IS NOT NULL"
            ).fetchone() == (True,)
            try:
                assert discover(alias) == ["order_summary"]
                assert discover(canonical) == ["order_summary", "orders"]
                assert lookups == [secondary_id, "ou_no_contact_fixture", secondary_id, primary_id]
                assert db.execute(
                    "SELECT name FROM gateway.feishu_subjects "
                    "WHERE subject_type='person' AND subject_id=%s",
                    (union_id,),
                ).fetchone() == ("飞书测试人员",)
                assert db.execute(
                    "SELECT name FROM gateway.feishu_subjects "
                    "WHERE subject_type='group' AND subject_id='oc_shared_fixture'"
                ).fetchone() == ("共享测试群",)
                assert db.execute(
                    "SELECT subject_id FROM gateway.object_grants "
                    "WHERE subject_type='person' AND subject_id=%s "
                    "AND object_name='orders' AND revoked_at IS NULL",
                    (primary_id,),
                ).fetchone() == (primary_id,)
                denied_discovery(
                    {**canonical, "sender_open_id": "ou_other_primary_fixture"},
                    primary_app,
                    409,
                    "mapping_identity_conflict",
                )
                with psycopg.connect(env.migration_dsn) as conn:
                    assert (
                        conn.execute(
                            "SELECT name FROM gateway.feishu_subjects WHERE subject_id='ou_other_primary_fixture'"
                        ).fetchone()
                        is None
                    )
                items = shared_items()
                assert [(item["app_id"], item["status"]) for item in items] == [
                    (primary_app, "enabled"),
                    (secondary_app, "enabled"),
                ]
                assert {item["union_id"] for item in items} == {union_id}
                assert all("data_source_id" not in item and "user_id" not in item for item in items)
                assert discover(canonical) == discover(alias) == ["order_summary", "orders"]
                assert discover({**alias, "chat_type": "group"}) == []
                receipt = pilot.execute(context=alias, token=tokens[secondary_app])
                metadata = pilot.execute(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema='pilot'",
                    context=alias,
                    token=tokens[secondary_app],
                )
                assert sorted(metadata.json()["rows"]) == [["order_summary"], ["orders"]]
                with psycopg.connect(env.settings.management_dsn) as runtime:
                    with pytest.raises(InsufficientPrivilege), runtime.transaction():
                        runtime.execute("UPDATE gateway.feishu_user_mapping SET disabled_at=now()")
                event = db.execute(
                    "SELECT details->>'union_id' FROM gateway.audit_events "
                    "WHERE request_id=%s AND action='sql.admitted'",
                    (receipt.headers["x-request-id"],),
                ).fetchone()
                assert event == (union_id,)
                pilot.execute(
                    "SELECT 1 FROM pilot.order_summary",
                    context=alias,
                    token=tokens[secondary_app],
                )
                pilot.execute(
                    context=alias,
                    token=tokens[primary_app],
                    expected=403,
                    code="source_scope_mismatch",
                )
                db.execute(
                    "UPDATE gateway.object_grants SET revoked_at=now() WHERE subject_id=%s",
                    (primary_id,),
                )
                assert discover(canonical) == ["order_summary"]
                assert discover(alias) == ["order_summary"]
                db.execute(
                    "UPDATE gateway.feishu_user_mapping SET disabled_at=now() "
                    "WHERE app_id=%s AND open_id=%s",
                    (secondary_app, secondary_id),
                )
                assert [item["status"] for item in shared_items()] == ["enabled", "disabled"]
                denied_discovery(alias, secondary_app, 403, "personal_scope_unavailable")
                db.execute(
                    "UPDATE gateway.feishu_user_mapping SET disabled_at=NULL WHERE app_id=%s AND open_id=%s",
                    (secondary_app, secondary_id),
                )
                db.execute(
                    "UPDATE gateway.feishu_user_mapping SET disabled_at=now() WHERE app_id=%s AND open_id=%s",
                    (primary_app, primary_id),
                )
                assert [item["status"] for item in shared_items()] == [
                    "disabled",
                    "enabled",
                ]
                pilot.execute(
                    context=canonical,
                    token=tokens[primary_app],
                    expected=403,
                    code="personal_scope_unavailable",
                )
                assert discover(alias) == ["order_summary"]
            finally:
                db.execute(
                    "DELETE FROM gateway.feishu_user_mapping WHERE union_id=%s",
                    (union_id,),
                )


@pytest.mark.integration
def test_gateway_app_registry(env: Environment) -> None:
    app_id = f"cli_apps_{uuid4().hex[:12]}"
    with TestClient(
        create_app(env.settings),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.32", 50000),
    ) as client:
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]

        for name in ("联调", "生产查询", "空分类"):
            created_category = pilot.post("app-categories", {"name": name}).json()
            assert created_category["name"] == name
        categories = pilot.get("app-categories")
        assert any(row["name"] == "未分类" for row in categories["items"])
        assert (
            pilot.post("app-categories", {"name": "联调"}, status=409).json()["error"]["code"]
            == "app_category_exists"
        )

        with pilot.as_role("owner") as headers:
            response = client.patch(
                "/api/admin/app-categories/%E7%A9%BA%E5%88%86%E7%B1%BB",
                headers=headers,
                json={"name": "空分类重命名"},
            )
        assert response.status_code == 200, response.text
        assert response.json()["name"] == "空分类重命名"
        pilot.delete("app-categories/%E7%A9%BA%E5%88%86%E7%B1%BB%E9%87%8D%E5%91%BD%E5%90%8D")

        created = pilot.post(
            "gateway-apps",
            {"app_id": app_id, "display_name": "Coverage app", "category": "联调"},
        ).json()
        assert created["status"] == "pending"
        assert created["enabled_capabilities"] == []
        assert created["category"] == "联调"

        with pilot.as_role("owner") as headers:
            in_use = client.delete("/api/admin/app-categories/%E8%81%94%E8%B0%83", headers=headers)
            default = client.delete(
                "/api/admin/app-categories/%E6%9C%AA%E5%88%86%E7%B1%BB", headers=headers
            )
        assert in_use.status_code == 409
        assert in_use.json()["error"]["code"] == "app_category_in_use"
        assert default.status_code == 409
        assert default.json()["error"]["code"] == "app_category_default"

        def update(payload: dict[str, object], status: int = 200):
            with pilot.as_role("owner") as headers:
                response = client.patch(
                    f"/api/admin/gateway-apps/{app_id}", headers=headers, json=payload
                )
            assert response.status_code == status, response.text
            return response

        pilot.post("gateway-apps", {"app_id": app_id, "display_name": "Duplicate"}, status=409)
        update(
            {"display_name": "Enabled app", "status": "enabled", "enabled_capabilities": []},
            status=422,
        )
        invalid_category = update(
            {
                "display_name": "Enabled app",
                "category": "不存在的分类",
                "status": "disabled",
                "enabled_capabilities": [],
            },
            status=422,
        )
        assert invalid_category.json()["error"]["code"] == "app_category_not_found"
        response = update(
            {
                "display_name": "Enabled app",
                "category": "生产查询",
                "status": "enabled",
                "enabled_capabilities": ["query_sql", "list_tables"],
            }
        )
        assert response.json()["enabled_capabilities"] == ["list_tables", "query_sql"]
        assert response.json()["category"] == "生产查询"

        listed = pilot.get("gateway-apps")
        record = next(row for row in listed["items"] if row["app_id"] == app_id)
        assert record["display_name"] == "Enabled app"
        assert record["active_tokens"] == 0
        assert record["last_call_at"] is None

        token = pilot.post(
            "execution-tokens",
            {"name": "Coverage token", "app_id": app_id, "expires_in_days": 1},
        ).json()
        assert token["app_id"] == app_id
        assert token["token"].startswith("qgw_")
        assert "token" not in pilot.get(f"execution-tokens?app_id={app_id}")["items"][0]
        assert pilot.get(f"execution-tokens?app_id={app_id}")["total"] == 1
        assert pilot.get(f"execution-tokens?record_id={token['id']}&app_id=cli_other")["total"] == 0
        assert pilot.get(f"gateway-apps/{app_id}")["app_id"] == app_id
        assert pilot.get(f"gateway-apps/{app_id}/tokens")["items"][0]["id"] == token["id"]

        with pilot.as_role("owner") as headers:
            response = client.delete(
                f"/api/admin/gateway-apps/cli_other/tokens/{token['id']}", headers=headers
            )
        assert response.status_code == 404, response.text
        assert (
            pilot.get(f"execution-tokens?record_id={token['id']}")["items"][0]["revoked_at"] is None
        )

        response = update(
            {"display_name": "Revoked app", "status": "revoked", "enabled_capabilities": []}
        )
        assert response.status_code == 200, response.text
        update(
            {"display_name": "Cannot change", "status": "disabled", "enabled_capabilities": []},
            status=409,
        )
        with pilot.as_role("owner") as headers:
            response = client.patch(
                "/api/admin/gateway-apps/cli_missing",
                headers=headers,
                json={
                    "display_name": "Missing",
                    "status": "disabled",
                    "enabled_capabilities": [],
                },
            )
        assert response.status_code == 404, response.text


@pytest.mark.integration
def test_gateway_app_permission_check(env: Environment, monkeypatch: pytest.MonkeyPatch) -> None:
    app_id, legacy_id, unconfigured_id = (f"cli_scope_{uuid4().hex[:12]}" for _ in range(3))
    app_secret, tenant_token = (secrets.token_urlsafe(32) for _ in range(2))
    settings = replace(
        env.settings,
        feishu_app_secret_key=Fernet.generate_key().decode(),
    )
    calls: list[str] = []
    scope_path = "https://open.feishu.cn/open-apis/application/v6/scopes"
    scopes = [
        {"scope_name": "im:chat:readonly", "grant_status": 1, "scope_type": "tenant"},
        {"scope_name": "contact:user.base:readonly", "grant_status": 2, "scope_type": None},
    ]
    scope_response: dict[str, Any] = {
        "code": 0,
        "data": {"scopes": scopes, "tenant_access_token": tenant_token},
    }
    auth_rejected = False

    class Response(io.BytesIO):
        code = 200

    def feishu_request(_opener: OpenerDirector, req: Request, *, timeout: int) -> Response:
        calls.append(req.full_url)
        if req.full_url == scope_path:
            assert req.get_method() == "GET"
            assert req.get_header("Authorization") == f"Bearer {tenant_token}"
            return Response(json.dumps(scope_response).encode())
        assert (
            req.full_url == "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
        )
        assert isinstance(req.data, bytes)
        payload = json.loads(req.data)
        assert payload["app_id"] == app_id and payload["app_secret"] == app_secret
        data = (
            {"code": 10003}
            if auth_rejected
            else {"code": 0, "tenant_access_token": tenant_token, "expire": 3600}
        )
        return Response(json.dumps(data).encode())

    monkeypatch.setattr(OpenerDirector, "open", feishu_request)
    with TestClient(create_app(settings), client=("127.0.0.33", 50000)) as client:
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        approver, pilot.approver_cookie = pilot.login(env.approver_username, env.approver_password)
        pilot.approver_csrf = approver["csrf_token"]
        client.cookies.clear()

        for registered_id in (app_id, legacy_id, unconfigured_id):
            pilot.post(
                "gateway-apps",
                {
                    "app_id": registered_id,
                    "display_name": "Permission check fixture",
                    **({"app_secret": app_secret} if registered_id == app_id else {}),
                },
            )

        app_path = f"gateway-apps/{app_id}"
        check = f"{app_path}/check-permissions"
        before = pilot.get(app_path)
        calls.clear()
        assert client.post(f"/api/admin/{check}", json={}).status_code == 401
        pilot.post(check, {}, who="approver", status=403)
        with pilot.as_role("owner") as headers:
            headers.pop("X-CSRF-Token")
            assert client.post(f"/api/admin/{check}", headers=headers, json={}).status_code == 403
        pilot.post(check, {"tenant_key": "other"}, status=422)
        failure = pilot.post(f"gateway-apps/{unconfigured_id}/check-permissions", {}, status=409)
        assert failure.json()["error"]["code"] == "feishu_credentials_missing"
        assert calls == []

        assert pilot.post(check, {}, status=200).json() == {"scopes": scopes}
        assert calls[-1] == scope_path
        assert pilot.get(app_path) == before
        legacy_failure = pilot.post(f"gateway-apps/{legacy_id}/check-permissions", {}, status=409)
        assert legacy_failure.json()["error"]["code"] == "feishu_credentials_missing"

        scope_response = {
            "code": 0,
            "data": {"scopes": [{"scope_name": "im:chat", "grant_status": True}]},
        }
        assert (
            pilot.post(check, {}, status=503).json()["error"]["code"]
            == "feishu_permissions_unavailable"
        )
        scope_response = {"code": 212100}
        assert (
            pilot.post(check, {}, status=409).json()["error"]["code"] == "feishu_app_not_installed"
        )
        auth_rejected = True
        assert (
            pilot.post(check, {}, status=422).json()["error"]["code"]
            == "feishu_credentials_rejected"
        )


@pytest.mark.integration
def test_gateway_connection_lifecycle(
    database_env: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gateway.admin import tokens
    from gateway.errors import ApiError
    from gateway.feishu.contacts import ContactIdentity, FeishuContactClient, GroupIdentity

    env = database_env
    with psycopg.connect(env.migration_dsn) as db:
        assert db.execute(
            "SELECT to_regclass('gateway.feishu_participant_names') IS NULL"
        ).fetchone() == (True,)
        assert (
            db.execute(
                "SELECT version FROM gateway.schema_migrations WHERE version IN (%s, %s)",
                ("031_feishu_participant_names", "032_drop_feishu_participant_names"),
            ).fetchall()
            == []
        )
    app_id, other_id = (f"cli_conn_{uuid4().hex[:12]}" for _ in range(2))
    path, other_path = (f"gateway-apps/{item}" for item in (app_id, other_id))
    options = {"name": "Fixture", "expires_in_days": 1}

    def seed_session(role: str) -> tuple[str, str]:
        # Exercise real session/CSRF and role checks, independently of directory transport.
        admin_id = uuid4().hex
        cookie = secrets.token_urlsafe(32)
        csrf = hashlib.sha256(f"admin-csrf:{cookie}".encode()).hexdigest()
        with psycopg.connect(env.migration_dsn) as db:
            db.execute(
                "INSERT INTO gateway.administrators (id,directory_id,entry_uuid,username,role) "
                "VALUES (%s,'connection_fixture',%s,%s,%s)",
                (admin_id, admin_id, admin_id, role),
            )
            db.execute(
                "INSERT INTO gateway.admin_sessions "
                "(token_hash,administrator_id,csrf_token,expires_at) "
                "VALUES (%s,%s,%s,now()+interval '1 hour')",
                (
                    hashlib.sha256(cookie.encode()).hexdigest(),
                    admin_id,
                    hashlib.sha256(csrf.encode()).hexdigest(),
                ),
            )
        return cookie, csrf

    settings = replace(
        env.settings,
        app_registry_required=True,
        feishu_app_secret_key=Fernet.generate_key().decode(),
    )
    secret = secrets.token_urlsafe(32)

    def verify(contact: FeishuContactClient) -> str:
        if contact.app_secret != secret:
            raise FeishuError("feishu_10003")
        return "fixture"

    monkeypatch.setattr(FeishuContactClient, "tenant_token", verify)
    with TestClient(create_app(settings)) as client:
        pilot = Pilot(client, env)
        pilot.owner_cookie, pilot.owner_csrf = seed_session("owner")
        pilot.approver_cookie, pilot.approver_csrf = seed_session("approver")
        assert client.get(f"/api/admin/{path}").status_code == 401
        payload = {"app_id": app_id, "display_name": "Connection", "app_secret": secret}
        pilot.post("gateway-apps", payload, who="approver", status=403)
        with pilot.as_role("owner") as headers:
            no_csrf = {key: value for key, value in headers.items() if key != "X-CSRF-Token"}
            assert (
                client.post("/api/admin/gateway-apps", headers=no_csrf, json=payload).status_code
                == 403
            )

        def fail_token_audit(*args: Any, **kwargs: Any) -> int:
            raise ApiError(503, "fixture_audit_unavailable", "Fixture audit unavailable")

        with monkeypatch.context() as patch:
            patch.setattr(tokens, "event", fail_token_audit)
            pilot.post("gateway-apps", payload, status=503)
        with pilot.as_role("owner") as headers:
            assert client.get(f"/api/admin/{path}", headers=headers).status_code == 404
        assert pilot.get(f"execution-tokens?app_id={app_id}")["total"] == 0
        with psycopg.connect(env.migration_dsn) as db:
            assert db.execute(
                "SELECT count(*) FROM gateway.audit_events WHERE resource=%s", (app_id,)
            ).fetchone() == (0,)

        pilot.post("gateway-apps", {**payload, "app_secret": "invalid"}, status=422)
        assert pilot.get(f"execution-tokens?app_id={app_id}")["total"] == 0
        created = pilot.post("gateway-apps", payload)
        assert secret not in created.text
        assert created.json()["app_secret_configured"] is True
        assert pilot.get(path)["app_secret_configured"] is True
        with psycopg.connect(env.migration_dsn) as db:
            stored = db.execute(
                "SELECT app_secret_ciphertext FROM gateway.gateway_apps WHERE app_id=%s", (app_id,)
            ).fetchone()
            assert stored and secret.encode() not in stored[0]
            assert stored[0].decode() not in json.dumps(pilot.get("gateway-apps"))
        assert created.headers["cache-control"] == "no-store"
        current = created.json()
        first = current["initial_token"]
        assert current["status"] == "pending" and current["active_tokens"] == 1
        assert first["app_id"] == app_id and first["app_status"] == "pending"
        lifetime = datetime.fromisoformat(first["expires_at"]) - datetime.fromisoformat(
            first["created_at"]
        )
        assert abs(lifetime - timedelta(days=730)) < timedelta(seconds=1)
        assert "initial_token" not in pilot.get(path)
        assert pilot.get(path)["active_tokens"] == 1
        pilot.post("gateway-apps", payload, status=409)
        assert pilot.get(f"{path}/tokens")["total"] == 1
        without = pilot.post(
            "gateway-apps", {"app_id": other_id, "display_name": "Other connection"}
        ).json()
        assert without["initial_token"] is None and without["active_tokens"] == 0
        pilot.post(f"{path}/tokens", {**options, "app_id": other_id}, status=422)
        pilot.post(f"{path}/tokens", {**options, "expires_in_days": 731}, status=422)
        second = pilot.post(
            f"{path}/tokens", {**options, "name": "Second", "expires_in_days": 730}
        ).json()
        other = pilot.post(f"{other_path}/tokens", options).json()
        assert second["app_id"] == app_id and other["app_id"] == other_id
        # Do not reuse the pilot group's shared grants from other integration tests.
        chat_id = f"oc_{app_id}"
        context = {"app_id": app_id, "chat_id": chat_id, "message_id": "om_connection_fixture"}
        denied = pilot.execute(
            context=context, token=first["token"], expected=403, code="app_not_enabled"
        )
        assert denied.headers.get("x-request-id")
        page = pilot.get(f"{path}/tokens?limit=1")
        assert page["total"] == 2 and len(page["items"]) == 1
        by_id = {item["id"]: item for item in pilot.get(f"{path}/tokens")["items"]}
        assert set(by_id) == {first["id"], second["id"]}
        assert by_id[first["id"]]["last_call_at"] == pilot.get(path)["last_call_at"]
        assert by_id[first["id"]]["last_call_at"] and by_id[second["id"]]["last_call_at"] is None
        assert all(
            not {"token", "token_hash", "tenant_key"}.intersection(item) for item in by_id.values()
        )
        assert pilot.get(f"{path}/tokens?record_id={other['id']}")["total"] == 0
        with pilot.as_role("owner") as headers:
            assert (
                client.delete(
                    f"/api/admin/{path}/tokens/{other['id']}", headers=headers
                ).status_code
                == 404
            )
            assert (
                client.patch(
                    f"/api/admin/{path}",
                    headers=headers,
                    json={
                        "display_name": "Disabled",
                        "status": "disabled",
                        "enabled_capabilities": [],
                    },
                ).status_code
                == 200
            )
        pilot.post(f"{path}/tokens", options, status=409)

        def lookup(
            contact: FeishuContactClient, open_id: str, *, require_name: bool = False
        ) -> ContactIdentity:
            assert contact.app_id == app_id and contact.app_secret == secret
            return ContactIdentity(
                "on_" + app_id, "Refreshed person" if require_name else "Fixture"
            )

        monkeypatch.setattr(FeishuContactClient, "lookup", lookup)
        monkeypatch.setattr(
            FeishuContactClient, "lookup_group", lambda *_: GroupIdentity("Fixture group")
        )
        update = {
            "display_name": "Enabled",
            "status": "enabled",
            "enabled_capabilities": ["query_sql", "list_tables"],
        }
        with pilot.as_role("owner") as headers:
            assert (
                client.patch(
                    f"/api/admin/{path}", headers=headers, json={**update, "app_secret": "invalid"}
                ).status_code
                == 422
            )
            assert (
                client.patch(f"/api/admin/{path}", headers=headers, json=update).status_code == 200
            )
        private = {**context, "chat_type": "p2p", "sender_open_id": "ou_" + app_id}
        pilot.execute(
            context=private, token=first["token"], expected=403, code="object_not_granted"
        )
        with psycopg.connect(env.migration_dsn) as db:
            assert db.execute(
                "SELECT union_id FROM gateway.feishu_user_mapping WHERE app_id=%s", (app_id,)
            ).fetchone() == ("on_" + app_id,)
            db.execute(
                "INSERT INTO gateway.approved_objects (schema,object_name,kind) VALUES ('pilot','orders','table') ON CONFLICT DO NOTHING"
            )
            db.execute(
                "INSERT INTO gateway.object_grants (id,subject_type,subject_id,schema,object_name) VALUES (%s,'person',%s,'pilot','orders')",
                (uuid4().hex, "on_" + app_id),
            )
        private_sql = pilot.execute(context=private, token=first["token"])
        private_rid = private_sql.headers["x-request-id"]
        assert pilot.get("sql-requests/" + private_rid)["sender_union_id"] == "on_" + app_id
        pilot.execute(
            context=context, token=first["token"], expected=403, code="object_not_granted"
        )
        participants = f"feishu-subjects/group/{chat_id}/participants"
        assert pilot.get(participants)["total"] == 1
        for _ in range(2):
            response = pilot.execute(
                context={**context, "sender_open_id": "ou_other"},
                token=first["token"],
                expected=403,
                code="object_not_granted",
            )
            detail = pilot.get("sql-requests/" + response.headers["x-request-id"])
            assert detail["sender_open_id"] == "ou_other"
            assert (
                detail["sender_name"] == "Fixture" and detail["sender_union_id"] == "on_" + app_id
            )
        assert pilot.get(participants)["total"] == 2
        pilot.execute(
            context={**context, "sender_open_id": "ou_wrong"},
            token=other["token"],
            expected=403,
            code="source_scope_mismatch",
        )
        assert pilot.get(participants)["total"] == 2
        with pilot.as_role("approver") as headers:
            assert client.get("/api/admin/" + participants, headers=headers).status_code == 403
        second_chat = chat_id + "_other"
        pilot.execute(
            context={**context, "sender_open_id": "ou_other", "chat_id": second_chat},
            token=first["token"],
            expected=403,
            code="object_not_granted",
        )
        assert (
            pilot.get(f"feishu-subjects/group/{second_chat}/participants")["items"][0]["open_id"]
            == "ou_other"
        )
        assert pilot.get(participants)["total"] == 2
        assert pilot.get(participants + "?app_id=" + other_id)["total"] == 0
        person_refresh = f"feishu-subjects/person/on_{app_id}/refresh-name"
        group_refresh = f"feishu-subjects/group/{chat_id}/refresh-name"
        pilot.post(person_refresh, {}, who="approver", status=403)
        with pilot.as_role("owner") as headers:
            without_csrf = {key: value for key, value in headers.items() if key != "X-CSRF-Token"}
            assert (
                client.post(
                    f"/api/admin/{person_refresh}", headers=without_csrf, json={}
                ).status_code
                == 403
            )
        assert pilot.post(person_refresh, {}, status=200).json()["name"] == "Refreshed person"
        monkeypatch.setattr(
            FeishuContactClient, "lookup_group", lambda *_: GroupIdentity("Refreshed group")
        )
        assert pilot.post(group_refresh, {}, status=200).json()["name"] == "Refreshed group"

        def missing_name(*args: Any, **kwargs: Any) -> ContactIdentity:
            raise ApiError(422, "feishu_name_unavailable", "Feishu did not return a user name")

        monkeypatch.setattr(FeishuContactClient, "lookup", missing_name)
        pilot.execute(
            context={**context, "sender_open_id": "ou_missing"},
            token=first["token"],
            expected=403,
            code="object_not_granted",
        )
        assert any(
            p["open_id"] == "ou_missing" and p["name"] is None
            for p in pilot.get(participants)["items"]
        )
        assert (
            pilot.post(person_refresh, {}, status=422).json()["error"]["code"]
            == "feishu_name_unavailable"
        )
        person = pilot.get(f"feishu-subjects?record_id=on_{app_id}")["items"][0]
        assert person["name"] == "Refreshed person"
        assert pilot.get("sql-requests/" + private_rid)["sender_name"] == "Fixture"
        pilot.execute(context=private, token=first["token"])
        with psycopg.connect(env.migration_dsn) as db:
            assert db.execute(
                "SELECT details->>'source', details->'after'->>'name' FROM gateway.audit_events "
                "WHERE action='feishu_subject.updated' AND details->>'app_id'=%s ORDER BY id",
                (app_id,),
            ).fetchall() == [("feishu", "Refreshed person"), ("feishu", "Refreshed group")]
        pilot.delete(f"{path}/tokens/{first['id']}")
        pilot.delete(f"{path}/tokens/{first['id']}")
        assert pilot.get(path)["active_tokens"] == 1
        assert pilot.get(f"execution-tokens?record_id={first['id']}")["items"][0]["revoked_at"]
        assert pilot.get(f"{other_path}/tokens")["items"][0]["revoked_at"] is None
        with psycopg.connect(env.migration_dsn) as db:
            events = db.execute(
                "SELECT action, details->>'app_id' FROM gateway.audit_events "
                "WHERE resource IN (%s,%s) AND action LIKE 'token.%%' ORDER BY id",
                (first["id"], second["id"]),
            ).fetchall()
        assert events == [
            ("token.issued", app_id),
            ("token.issued", app_id),
            ("token.revoked", app_id),
        ]

        other_record = f"gateway-apps/{other_id}/tokens/{first['id']}/record"
        record = f"gateway-apps/{app_id}/tokens/{first['id']}/record"
        with pilot.as_role("approver") as headers:
            assert client.delete(f"/api/admin/{record}", headers=headers).status_code == 403
            assert client.delete(f"/api/admin/{path}", headers=headers).status_code == 403
        with pilot.as_role("owner") as headers:
            assert (
                client.delete(
                    f"/api/admin/{record}",
                    headers={k: v for k, v in headers.items() if k != "X-CSRF-Token"},
                ).status_code
                == 403
            )
            assert (
                client.delete(
                    f"/api/admin/{other_record}",
                    headers=headers,
                ).status_code
                == 404
            )
        pilot.delete(record)
        pilot.delete(record)
        assert pilot.get(f"execution-tokens?record_id={first['id']}")["total"] == 0
        assert pilot.get(f"{path}/tokens")["total"] == 1
        pilot.delete(path)
        assert pilot.get(f"execution-tokens?app_id={app_id}")["total"] == 0
        assert pilot.get(f"{other_path}/tokens")["total"] == 1
        assert pilot.get(f"feishu-subjects?record_id=on_{app_id}")["total"] == 1
        with psycopg.connect(env.migration_dsn) as db:
            history = db.execute(
                "SELECT count(*) FROM gateway.sql_requests WHERE token_id=%s", (first["id"],)
            ).fetchone()
            assert history and history[0] > 0
            assert db.execute(
                "SELECT count(*) FROM gateway.execution_tokens WHERE app_id=%s AND deleted_at IS NOT NULL AND revoked_at IS NOT NULL",
                (app_id,),
            ).fetchone() == (2,)
        pilot.post("gateway-apps", {"app_id": app_id, "display_name": "New"})
        assert pilot.get(path)["app_secret_configured"] is False
        assert pilot.get(path)["active_tokens"] == 0
        pilot.execute(
            context=private, token=second["token"], expected=401, code="invalid_execution_token"
        )


@pytest.mark.integration
def test_global_settings(env: Environment) -> None:
    path = "/api/admin/settings"
    with TestClient(create_app(env.settings), client=("127.0.0.46", 50000)) as client:
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]
        with pilot.as_role("owner") as headers:
            before = client.get(path, headers=headers).json()
            options = {"ui.sample": {"active": True, "values": [1, "two"]}}
            result = client.patch(path, headers=headers, json={"options": options})
            assert result.status_code == 200, result.text
            assert result.json()["options"]["ui.sample"] == options["ui.sample"]
            assert result.json()["catalog"] == before["catalog"]
            assert (
                client.patch(path, headers=headers, json={"options": {"catalog": 1}}).status_code
                == 422
            )
            assert (
                client.patch(path, headers=headers, json={"options": {"ui.sample": None}}).json()[
                    "options"
                ]
                == before["options"]
            )


@pytest.mark.integration
def test_history_guard(env: Environment, tmp_path: Path) -> None:
    db = conninfo_to_dict(env.migration_dsn)
    svc = tmp_path / "pg_service.conf"
    svc.write_text(
        "[fixture]\n" + "".join(f"{k}={db[k]}\n" for k in ("dbname", "user", "host", "port"))
    )
    config = {
        **os.environ,
        "PGSERVICEFILE": str(svc),
        "PGSERVICE": "fixture",
        "PGPASSWORD": str(db["password"]),
        "GATEWAY_MANAGEMENT_DB_NAME": str(db["dbname"]),
        "GATEWAY_MANAGEMENT_DB_SCHEMA": "gateway",
        "GATEWAY_FEISHU_TENANT_KEY": env.settings.feishu_tenant_key,
    }
    cmd = [sys.executable, str(Path(__file__).resolve().parents[2] / "scripts/history-guard.py")]

    def run(*args: str) -> str:
        return subprocess.check_output([*cmd, *args], env=config, text=True)

    report = str(tmp_path / "before.json")
    run("snapshot", "--manifest", report)
    run("repair")
    assert "verified: 18 tables" in run("verify", "--manifest", report)
    run("repair", "--apply")
    assert "participant rows changed: 0" in run("repair", "--apply")
    config["GATEWAY_FEISHU_TENANT_KEY"] = "wrong"
    with pytest.raises(subprocess.CalledProcessError):
        run("repair", "--apply")


@pytest.mark.integration
def test_enterprise_database_boundary(env: Environment, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    from gateway.enterprise import identity
    from gateway.enterprise.tools import MODELS

    for key, value in dict(
        ISSUER="https://issuer.test",
        ORIGIN="https://gateway.test",
        DIRECTORY="ldap",
        CLIENTS="cli",
        WEB_CLIENT="workspace",
    ).items():
        monkeypatch.setenv("GATEWAY_ENTERPRISE_" + key, value)
    now = int(time.time())

    def directory(endpoint: str, fields: dict[str, str]) -> dict[str, Any]:
        token = fields["token"]
        user = token.split(".")[0]
        web = token.endswith(".web")
        return dict(
            iss="https://issuer.test",
            directory="ldap",
            sub=user,
            stable_id=user,
            preferred_username="employee",
            name="Employee",
            active=True,
            directory_active=True,
            scope="workspace" if web else "gateway.read",
            aud="https://gateway.test/me" if web else "https://gateway.test/mcp",
            sid=token,
            exp=now + 600,
            iat=now,
            auth_time=now,
            client_id="workspace" if web else "cli",
        )

    monkeypatch.setattr(identity, "remote", directory)
    app = create_app(env.settings)
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.91", 52000)) as client:
        pilot = Pilot(client, env)
        owner, pilot.owner_cookie = pilot.login(env.owner_username, env.owner_password)
        pilot.owner_csrf = owner["csrf_token"]

        def rpc(name: str, args: dict[str, Any], token: str = "one.cli") -> dict[str, Any]:
            result = client.post(
                "/mcp",
                headers={
                    "Authorization": "Bearer " + token,
                    "Accept": "application/json, text/event-stream",
                },
                json={
                    "jsonrpc": "2.0",
                    "method": "tools/call",
                    "id": 1,
                    "params": {"name": name, "arguments": args},
                },
            )
            assert result.status_code == 200, result.text
            return dict(result.json()["result"])

        assert rpc("list_authorized_objects", {})["isError"]
        with pilot.as_role("owner") as headers:

            def admin(path: str, method: str = "GET", body: dict[str, Any] | None = None) -> Any:
                res = client.request(method, "/api/admin/" + path, headers=headers, json=body)
                assert res.is_success, (path, res.text)
                return res.json()

            admin("mcp-service", "PATCH", {"version": 1, "enabled": True, "tools": list(MODELS)})
            admin(
                "enterprise-visibility",
                "PUT",
                {"schema": "pilot", "table": "orders", "discoverable": True},
            )
            assert rpc("list_authorized_objects", {})["structuredContent"]["total"] == 0
            # A concurrent discovery consumes admission capacity but cannot consume SQL slots.
            principal = identity.authenticate(app.state.services, "one.cli")
            active = app.state.services.active_mcp_employees
            active.add(principal.employee)
            try:
                blocked = rpc(next(iter(MODELS)), {})
                assert blocked["isError"]
                assert json.loads(blocked["content"][0]["text"])["code"] == "mcp_busy"
                assert principal.employee in active
                assert not app.state.services.execution_slots.locked()
            finally:
                active.remove(principal.employee)
            item = admin("enterprise-users")["items"][0]
            route = "enterprise-users/" + item["id"]
            admin(
                route + "/grants",
                "POST",
                {
                    "schema": "pilot",
                    "table": "orders",
                    "reason": "enterprise isolation",
                    "version": item["version"],
                },
            )
            assert rpc("list_authorized_objects", {})["structuredContent"]["total"] == 1
            assert rpc("list_authorized_objects", {}, "two.cli")["structuredContent"]["total"] == 0
            assert rpc("describe_table", {"schema": "pilot", "table": "orders"})["isError"] is False
            assert (
                rpc(
                    "read_rows",
                    {"schema": "pilot", "table": "orders", "columns": ["id"], "limit": 1},
                )["isError"]
                is False
            )
            sql = {"sql": "SELECT * FROM pilot.orders LIMIT 1"}
            allowed = rpc("query_sql", sql)
            assert not allowed["isError"], allowed
            rid = allowed["structuredContent"]["request_id"]
            assert admin("enterprise-queries/" + rid + "/original")["sql"] == sql["sql"]
            assert rpc("query_sql", sql, "two.cli")["isError"]
            for other in (
                "SELECT * FROM pilot.order_summary",
                "SELECT * FROM pilot.orders JOIN pilot.order_summary ON true",
                "DELETE FROM pilot.orders",
                "SELECT * FROM pg_catalog.pg_class",
                "SELECT * FROM pilot.orders; SELECT * FROM pilot.orders",
            ):
                assert rpc("query_sql", {"sql": other})["isError"]
            assert rpc("query_sql", {**sql, "employee": item["id"]})["isError"]
            assert admin("enterprise/overview")["users"]
            assert "apps" in admin("enterprise/navigation")
            assert admin("enterprise/requests")["total"] >= 1
            assert admin("mcp-calls")["total"] > 0
            grant = admin(route + "/grants")["items"][0]
            detail = admin(route)
            assert admin("enterprise/navigation")["categories"]
            binding = {"version": detail["version"], "identity": "ou_verified_employee"}
            updated = admin(route + "/oa-binding", "PUT", binding)
            assert updated["version"] == detail["version"] + 1
            assert (
                client.put(
                    "/api/admin/" + route + "/oa-binding", headers=headers, json=binding
                ).status_code
                == 409
            )
            assert (
                client.patch(
                    "/api/admin/mcp-service",
                    headers=headers,
                    json={"version": 1, "enabled": False, "tools": []},
                ).status_code
                == 409
            )
            detail = admin(route)
            assert detail["version"] == updated["version"]
            assert (
                client.post(
                    "/mcp", json={}, headers={"Authorization": "Bearer one.web"}
                ).status_code
                == 401
            )
            assert (
                client.post(
                    "/mcp",
                    json={},
                    headers={"Authorization": "Bearer one.cli", "Origin": "https://other.test"},
                ).status_code
                == 403
            )
            assert (
                client.post(
                    "/mcp",
                    json={},
                    headers={"Authorization": "Bearer one.cli", "MCP-Protocol-Version": "invalid"},
                ).status_code
                == 400
            )
            assert (
                client.get("/.well-known/oauth-protected-resource/mcp")
                .json()["resource"]
                .endswith("/mcp")
            )
            admin(
                route
                + "/grants/"
                + grant["id"]
                + "/sources/"
                + grant["generation"]
                + "?version="
                + str(detail["version"]),
                "DELETE",
            )
            assert rpc("query_sql", sql)["isError"]
            stale = (
                route
                + "/grants/"
                + grant["id"]
                + "/sources/"
                + grant["generation"]
                + "?version="
                + str(detail["version"])
            )
            assert client.delete("/api/admin/" + stale, headers=headers).status_code == 409
            from uuid import uuid4

            from gateway.enterprise import approvals as jobs
            from gateway.errors import ApiError

            oa = FeishuOASettings(
                "cli_enterprise_fixture",
                "synthetic-secret",
                "239BD14D-5C03-4EF3-9C90-B55F325614CB",
                "reason",
                "details",
                "object",
            )
            sv = replace(app.state.services, settings=replace(env.settings, feishu_oa=oa))
            monkeypatch.setenv(
                "GATEWAY_ENTERPRISE_TEMPLATE", "239BD14D-5C03-4EF3-9C90-B55F325614CB"
            )
            submission_id = uuid4()
            uid = item["id"]

            def apply() -> dict[str, Any]:
                return jobs.submit(
                    sv, uid, "pilot", "orders", "inventory reconciliation", submission_id
                )

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: apply(), range(2)))
            assert results[0]["id"] == results[1]["id"]
            with pytest.raises(ApiError):
                jobs.submit(sv, uid, "pilot", "orders", "different reason", submission_id)
            with pytest.raises(ApiError):
                jobs.submit(sv, uid, "pilot", "orders", "parallel application", uuid4())
            with sv.management.connection() as conn:
                job = conn.execute(
                    "SELECT * FROM enterprise_applications WHERE id=%s", (results[0]["id"],)
                ).fetchone()
                assert job
                conn.execute(
                    "UPDATE enterprise_applications SET oa_id='isolated-application',state='approved_pending_grant' WHERE id=%s",
                    (job["id"],),
                )
            approved = jobs.Application(
                job["id"].hex,
                job["template"],
                job["applicant"],
                "isolated-application",
                job["form"],
            )
            jobs.activate(sv, replace(approved, oa_applicant_open_id="ou_mismatch"))
            assert rpc("query_sql", sql)["isError"]
            jobs.activate(sv, replace(approved, oa_form=[]))
            assert rpc("query_sql", sql)["isError"]
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(lambda _: jobs.activate(sv, approved), range(2)))
            assert not rpc("query_sql", sql)["isError"]
            assert admin(route + "/grants")["total"] == 2
            assert len(admin("enterprise/overview")["grants"]) == 1
            assert admin("enterprise-approvals/" + str(job["id"]))["state"] == "effective"
            rev = admin(route)["version"]
            admin(route, "PATCH", {"enabled": False, "version": rev})
            assert (
                client.post(
                    "/mcp", json={}, headers={"Authorization": "Bearer one.cli"}
                ).status_code
                == 403
            )
            admin(route, "PATCH", {"enabled": True, "version": rev + 1})
            assert client.post(
                "/mcp", json={}, headers={"Authorization": "Bearer one.cli"}
            ).status_code in (
                401,
                403,
            )
            # The isolated issuer and gateway advance together past the database fence.
            # Never depend on host/DB clock skew, scheduling or second boundaries.
            from types import SimpleNamespace

            with sv.management.connection() as conn:
                fresh = conn.execute(
                    "SELECT ceil(extract(epoch FROM login_after)) AS ts FROM enterprise_users WHERE id=%s",
                    (uid,),
                ).fetchone()
                assert fresh
                now = max(int(time.time()), int(fresh["ts"]) + 1)
            monkeypatch.setattr(identity, "time", SimpleNamespace(time=lambda: float(now)))
            admin("mcp-service", "PATCH", {"version": 2, "enabled": False, "tools": []})
        for account in ("one.web", "two.web"):
            client.cookies.clear()
            client.cookies.set(
                identity.COOKIE, env.settings.sql_original_cipher.encrypt(account.encode()).decode()
            )
            assert client.get("/api/me").status_code == 200
            assert client.get("/api/admin/enterprise-users").status_code == 401
            assert client.get("/api/me/workspace").status_code == 200
            assert client.get("/api/me/sql-requests/" + rid).status_code == (
                200 if account == "one.web" else 404
            )
            assert client.get("/api/me/applications").status_code == 200
            response = client.get("/api/me/authorizations")
            assert response.status_code == 200
            if account == "one.web":
                own = response.json()["items"][0]["id"]
                assert client.delete("/api/me/authorizations/" + own).status_code == 403
                assert client.get("/api/admin/enterprise/navigation").status_code == 401
            else:
                protected = {
                    "Origin": "https://gateway.test",
                    "X-CSRF-Token": client.get("/api/me").json()["csrf_token"],
                }
                assert (
                    client.delete("/api/me/authorizations/" + own, headers=protected).status_code
                    == 404
                )
                second = response.json()["items"][0]["id"]
                for _ in range(2):
                    assert (
                        client.delete(
                            "/api/me/authorizations/" + second, headers=protected
                        ).status_code
                        == 204
                    )
                assert (
                    client.post(
                        "/mcp", json={}, headers={"Authorization": "Bearer two.cli"}
                    ).status_code
                    == 401
                )

                def revoke(endpoint: str, data: dict[str, str]) -> dict[str, Any]:
                    assert endpoint == "REVOKE_URL" and data == {
                        "sid": "two.cli",
                        "client_id": "cli",
                    }
                    return {"revoked": True}

                monkeypatch.setattr(jobs, "remote", revoke)
                with sv.management.connection() as conn:
                    conn.execute(
                        "UPDATE enterprise_instances SET retry_at=now()+interval '1 hour' WHERE revoked_at IS NOT NULL AND id<>%s",
                        (second,),
                    )
                    conn.execute(
                        "UPDATE enterprise_instances SET retry_at=now() WHERE id=%s", (second,)
                    )
                assert jobs.compensate(sv)
                with sv.management.connection() as conn:
                    assert conn.execute(
                        "SELECT compensated_at IS NOT NULL AS done FROM enterprise_instances WHERE id=%s",
                        (second,),
                    ).fetchone()["done"]


@pytest.mark.integration
def test_enterprise_pkce_callback(env: Environment, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the HTTPS cookie flow with an isolated token and introspection contract."""
    import base64
    from urllib.parse import parse_qs, urlsplit

    from gateway.enterprise import identity

    origin = "https://gateway.test"
    issuer = "https://issuer.test"
    for name, value in {
        "ORIGIN": origin,
        "ISSUER": issuer,
        "WEB_CLIENT": "workspace",
        "AUTH_URL": issuer + "/authorize",
        "DIRECTORY": "ldap",
    }.items():
        monkeypatch.setenv("GATEWAY_ENTERPRISE_" + name, value)

    challenge = ""
    exchanges = []

    def provider(endpoint: str, fields: dict[str, str]) -> dict[str, Any]:
        if endpoint == "TOKEN_URL":
            verifier = fields["code_verifier"]
            assert (
                base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                .decode()
                .rstrip("=")
                == challenge
            )
            assert fields["resource"] == origin + "/me"
            assert fields["redirect_uri"] == origin + "/api/me/callback"
            exchanges.append(fields["code"])
            return {"access_token": "isolated.workspace"}
        assert endpoint == "INTROSPECTION_URL" and fields == {"token": "isolated.workspace"}
        now = int(time.time())
        return dict(
            iss=issuer,
            directory="ldap",
            sub="pkce",
            stable_id="pkce",
            preferred_username="pkce",
            name="Directory fixture",
            active=True,
            directory_active=True,
            scope="workspace",
            aud=origin + "/me",
            sid="pkce-flow",
            exp=now + 600,
            iat=now,
            auth_time=now,
            client_id="workspace",
        )

    monkeypatch.setattr(identity, "remote", provider)
    with TestClient(create_app(env.settings), base_url=origin, follow_redirects=False) as client:
        login = client.get("/api/me/login")
        assert login.status_code == 303
        loc = urlsplit(login.headers["location"])
        params = parse_qs(loc.query)
        assert loc.hostname == "issuer.test" and params["code_challenge_method"] == ["S256"]
        challenge = params["code_challenge"][0]
        state = params["state"][0]
        callback = "/api/me/callback"
        query = {"state": state, "iss": issuer, "code": "isolated"}
        for changes in [{"state": "wrong"}, {"iss": "https://other.test"}]:
            assert client.get(callback, params={**query, **changes}).status_code == 401
        assert (
            client.get(callback, params=[*query.items(), ("code", "duplicate")]).status_code == 401
        )
        assert not exchanges
        result = client.get(callback, params=query)
        assert result.status_code == 303 and result.headers["location"] == "/me"
        assert (
            "Secure" in result.headers["set-cookie"] and "HttpOnly" in result.headers["set-cookie"]
        )
        assert identity.FLOW not in client.cookies
        assert client.get("/api/me").json()["account"] == "pkce"
        assert client.get(callback, params=query).status_code == 401
        assert exchanges == ["isolated"]


@pytest.mark.integration
def test_enterprise_upgrade_preserves_legacy_rows(env: Environment) -> None:
    from gateway.db import MIGRATION_SCHEMA_PREFIX

    directory = Path(__file__).resolve().parents[1] / "migrations"
    with psycopg.connect(env.migration_dsn) as owner:
        owner.execute("CREATE SCHEMA upgrade_fixture")
        owner.execute("SET LOCAL search_path=upgrade_fixture,pg_catalog,pg_temp")
        owner.execute(
            "SELECT set_config('gateway.migration_tenant_key', %s,true)",
            (env.settings.feishu_tenant_key,),
        )
        owner.execute(
            "CREATE TABLE schema_migrations(version text PRIMARY KEY,applied_at timestamptz NOT NULL DEFAULT now())"
        )
        for file in sorted(directory.glob("[0-9]*.sql")):
            if file.name.startswith("040_"):
                break
            owner.execute(MIGRATION_SCHEMA_PREFIX.sub("upgrade_fixture.", file.read_text()))
            owner.execute("INSERT INTO schema_migrations(version) VALUES (%s)", (file.stem,))
        owner.execute(
            "INSERT INTO sql_requests(request_id,status,grant_ids) VALUES ('old-request','denied','[]')"
        )
        owner.execute(
            "INSERT INTO audit_events(actor,action,resource) VALUES ('pilot','read','old-request')"
        )
        owner.execute("INSERT INTO approved_objects VALUES ('legacy','orders','table')")

    def snapshot() -> list[tuple[Any, ...]]:
        with psycopg.connect(env.migration_dsn) as owner:
            owner.execute("SET LOCAL search_path=upgrade_fixture,pg_catalog,pg_temp")
            return owner.execute("""SELECT status,count(*),jsonb_agg(grant_ids),
              (SELECT count(*) FROM audit_events WHERE resource='old-request'),
              (SELECT count(*) FROM approved_objects), (SELECT count(*) FROM object_grants)
              FROM sql_requests GROUP BY status ORDER BY status""").fetchall()

    before = snapshot()
    assert before and before[0][1] == 1
    for _ in range(2):
        migrate(
            env.migration_dsn,
            expected_database="gw_management",
            tenant_key=env.settings.feishu_tenant_key,
            schema_name="upgrade_fixture",
            app_role="gw_management_app",
        )
        assert snapshot() == before
        with psycopg.connect(env.migration_dsn) as owner:
            assert owner.execute("SELECT enabled FROM upgrade_fixture.mcp_policy").fetchall() == [
                (False,)
            ]
            assert owner.execute(
                "SELECT count(*) FROM upgrade_fixture.enterprise_grants"
            ).fetchone() == (0,)
            assert owner.execute(
                "SELECT count(*) FROM upgrade_fixture.schema_migrations WHERE version='040_enterprise'"
            ).fetchone() == (1,)
