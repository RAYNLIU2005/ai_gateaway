import os

import pytest
from cryptography.fernet import Fernet
from psycopg.conninfo import conninfo_to_dict

from gateway.config import Settings, management_migration_conninfo


@pytest.fixture(autouse=True)
def settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in os.environ:
        if name.startswith("GATEWAY_"):
            monkeypatch.delenv(name)
    for name, value in {
        "ADMIN_ORIGIN": "https://admin.example.invalid",
        "LDAP_URI": "ldaps://ldap.example.invalid",
        "LDAP_BASE_DN": "dc=example,dc=invalid",
        "LDAP_BIND_DN": "cn=lookup,dc=example,dc=invalid",
        "LDAP_BIND_PASSWORD": "test-only",
        "SQL_ORIGINAL_KEY": Fernet.generate_key().decode(),
        "FEISHU_TENANT_KEY": "tenant_test",
    }.items():
        monkeypatch.setenv(f"GATEWAY_{name}", value)
    for role in ("MANAGEMENT", "EXECUTION"):
        _split(monkeypatch, role)


def _split(monkeypatch: pytest.MonkeyPatch, role: str, **overrides: str) -> None:
    for key, value in {
        "HOST": "db.example.invalid",
        "NAME": role.lower(),
        "USER": f"{role.lower()}_user",
        "PASSWORD": "test $secret @'\\ # value",
        **overrides,
    }.items():
        monkeypatch.setenv(f"GATEWAY_{role}_DB_{key}", value)


def test_runtime_requires_fields_not_legacy_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GATEWAY_MANAGEMENT_DB_HOST")
    monkeypatch.setenv(
        "GATEWAY_MANAGEMENT_DSN", "host=legacy.invalid dbname=management user=manager"
    )
    with pytest.raises(ValueError, match="Missing required setting GATEWAY_MANAGEMENT_DB_HOST"):
        Settings.from_env()


def test_split_db_fields_preserve_password_and_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    _split(monkeypatch, "MANAGEMENT", SSLROOTCERT="/run/gateway-certs/ca.pem")
    _split(monkeypatch, "EXECUTION", HOST="192.0.2.10", PORT="15432")
    settings = Settings.from_env()
    assert conninfo_to_dict(settings.management_dsn) == {
        "host": "db.example.invalid",
        "port": "5432",
        "dbname": "management",
        "user": "management_user",
        "password": "test $secret @'\\ # value",
        "sslmode": "verify-full",
        "sslrootcert": "/run/gateway-certs/ca.pem",
    }
    execution = conninfo_to_dict(settings.execution_dsn)
    assert (execution["host"], execution["port"], execution["user"]) == (
        "192.0.2.10",
        "15432",
        "execution_user",
    )
    assert "test $secret" not in repr(settings)


def test_migration_reuses_management_endpoint_and_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    _split(monkeypatch, "MANAGEMENT", PORT="15432", SSLROOTCERT="/ca.pem")
    monkeypatch.setenv("GATEWAY_MANAGEMENT_MIGRATION_DB_USER", "migrator")
    password = "test $secret @'\\ # value"
    monkeypatch.setenv("GATEWAY_MANAGEMENT_MIGRATION_DB_PASSWORD", password)
    settings = Settings.from_env()
    assert conninfo_to_dict(management_migration_conninfo(settings)) == {
        **conninfo_to_dict(settings.management_dsn),
        "user": "migrator",
        "password": password,
    }


def test_migration_requires_independent_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings.from_env()
    with pytest.raises(ValueError, match="GATEWAY_MANAGEMENT_MIGRATION_DB_USER"):
        management_migration_conninfo(settings)
    monkeypatch.setenv("GATEWAY_MANAGEMENT_MIGRATION_DB_USER", "migrator")
    with pytest.raises(ValueError, match="GATEWAY_MANAGEMENT_MIGRATION_DB_PASSWORD"):
        management_migration_conninfo(settings)
    monkeypatch.setenv("GATEWAY_MANAGEMENT_MIGRATION_DB_PASSWORD", "test-only")
    for username in ("management_user", "execution_user"):
        monkeypatch.setenv("GATEWAY_MANAGEMENT_MIGRATION_DB_USER", username)
        with pytest.raises(ValueError, match="distinct migration role"):
            management_migration_conninfo(settings)


@pytest.mark.parametrize("port", ["0", "65536", "not-a-port"])
def test_rejects_invalid_port_without_echoing_value(
    monkeypatch: pytest.MonkeyPatch, port: str
) -> None:
    _split(monkeypatch, "EXECUTION", PORT=port)
    with pytest.raises(ValueError, match="^Invalid port setting GATEWAY_EXECUTION_DB_PORT$"):
        Settings.from_env()


def test_rejects_missing_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    _split(monkeypatch, "MANAGEMENT", PASSWORD="")
    with pytest.raises(ValueError, match="Missing required setting GATEWAY_MANAGEMENT_DB_PASSWORD"):
        Settings.from_env()


def test_split_fields_cannot_bypass_dual_database_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    _split(monkeypatch, "EXECUTION", NAME="management")
    with pytest.raises(ValueError, match="distinct database and role names"):
        Settings.from_env()


def test_regex_oa_reuses_existing_definition_without_a_configured_applicant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GATEWAY_REGEX_GRANT_OA_ENABLED", "true")
    with pytest.raises(ValueError, match="Regex grant OA requires Feishu OA"):
        Settings.from_env()

    for name, value in {
        "OA_ENABLED": "true",
        "APP_ID": "cli_fixture",
        "APP_SECRET": "fixture",
        "APPROVAL_CODE": "11111111-1111-1111-1111-111111111111",
        "APPROVAL_REASON_WIDGET_ID": "reason",
        "APPROVAL_DETAILS_WIDGET_ID": "details",
        "APPROVAL_OBJECT_WIDGET_ID": "object",
    }.items():
        monkeypatch.setenv(f"GATEWAY_FEISHU_{name}", value)
    settings = Settings.from_env()
    assert settings.regex_grant_oa_enabled
    assert settings.feishu_oa is not None


def test_management_schema_defaults_to_public_and_accepts_gateway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert Settings.from_env().management_schema == "public"
    monkeypatch.setenv("GATEWAY_MANAGEMENT_DB_SCHEMA", "gateway")
    assert Settings.from_env().management_schema == "gateway"


@pytest.mark.parametrize(
    "schema", ["", "pg_catalog", "pg_temp", "information_schema", "public,gateway", "x" * 64]
)
def test_invalid_management_schema_is_rejected(
    monkeypatch: pytest.MonkeyPatch, schema: str
) -> None:
    monkeypatch.setenv("GATEWAY_MANAGEMENT_DB_SCHEMA", schema)
    with pytest.raises(ValueError, match="GATEWAY_MANAGEMENT_DB_SCHEMA"):
        Settings.from_env()
