"""Verify the migration-owned execution record ACL on disposable PostgreSQL."""

import os
from uuid import uuid4

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict
from psycopg.errors import InsufficientPrivilege

from gateway.db import migrate


@pytest.mark.integration
def test_sql_request_acl_is_restricted_for_new_and_upgraded_databases() -> None:
    app_dsn = os.environ.get("GATEWAY_TEST_MANAGEMENT_DSN")
    if app_dsn is None:
        pytest.skip("run with scripts/test-services.py to provision disposable PostgreSQL")
    migration_dsn = os.environ["GATEWAY_TEST_MIGRATION_DSN"]
    dbname = "gw_management"
    role = "gw_management_app"
    for dsn, user in ((app_dsn, role), (migration_dsn, "gw_migrator")):
        params = conninfo_to_dict(dsn)
        assert (params.get("host"), params.get("dbname"), params.get("user")) == (
            "127.0.0.1",
            dbname,
            user,
        )

    def check_permissions() -> None:
        with psycopg.connect(app_dsn, autocommit=True) as app:
            assert app.execute("""
                SELECT has_table_privilege('gateway.sql_requests', 'INSERT'),
                       has_table_privilege('gateway.sql_requests', 'UPDATE'),
                       has_table_privilege('gateway.sql_requests', 'DELETE')
            """).fetchone() == (True, False, False)
            columns = app.execute("""
                SELECT column_name FROM information_schema.columns
                WHERE table_schema = 'gateway' AND table_name = 'sql_requests'
                  AND has_column_privilege('gateway.sql_requests', column_name, 'UPDATE')
            """).fetchall()
            assert {column for (column,) in columns} == {
                "status",
                "error_code",
                "row_count",
                "column_count",
                "truncated",
                "elapsed_ms",
                "finished_at",
            }

            with app.transaction(force_rollback=True):
                request_id = uuid4().hex
                app.execute(
                    "INSERT INTO gateway.sql_requests (request_id, status) VALUES (%s, 'executing')",
                    (request_id,),
                )
                updated = app.execute(
                    """
                    UPDATE gateway.sql_requests SET status = 'succeeded', error_code = NULL,
                        row_count = 1, elapsed_ms = 1, finished_at = now()
                    WHERE request_id = %s AND status = 'executing'
                    """,
                    (request_id,),
                )
                assert updated.rowcount == 1
                app.execute(
                    "INSERT INTO gateway.sql_request_originals (request_id,ciphertext) VALUES (%s,%s)",
                    (request_id, b"synthetic ciphertext"),
                )
                for statement in (
                    "UPDATE gateway.sql_request_originals SET expires_at = now()",
                    "DELETE FROM gateway.sql_request_originals",
                ):
                    with pytest.raises(InsufficientPrivilege), app.transaction():
                        app.execute(statement)
                app.execute("SELECT gateway.purge_expired_sql_originals()")
                assert app.execute(
                    "SELECT 1 FROM gateway.sql_request_originals WHERE request_id=%s", (request_id,)
                ).fetchone() == (1,)
                with pytest.raises(InsufficientPrivilege), app.transaction():
                    app.execute(
                        "UPDATE gateway.sql_requests SET policy_version = 'fixture' "
                        "WHERE request_id = %s",
                        (request_id,),
                    )

    migrate(
        migration_dsn,
        expected_database=dbname,
        app_role=role,
        tenant_key="tenant_pilot",
        schema_name="gateway",
    )
    check_permissions()

    with psycopg.connect(migration_dsn) as owner:
        owner.execute("GRANT UPDATE ON TABLE gateway.sql_requests TO gw_management_app")
    with psycopg.connect(app_dsn) as app:
        assert app.execute(
            "SELECT has_table_privilege('gateway.sql_requests', 'UPDATE')"
        ).fetchone() == (True,)

    migrate(
        migration_dsn,
        expected_database=dbname,
        app_role=role,
        tenant_key="tenant_pilot",
        schema_name="gateway",
    )
    check_permissions()
