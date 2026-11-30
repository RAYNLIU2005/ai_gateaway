import os

import pytest
from cryptography.fernet import Fernet
from psycopg.conninfo import conninfo_to_dict

from gateway.config import Settings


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
        "MANAGEMENT_DSN": "dbname=management user=manager",
        "EXECUTION_DSN": "dbname=business user=reader",
    }.items():
        monkeypatch.setenv(f"GATEWAY_{name}", value)


def _split(monkeypatch: pytest.MonkeyPatch, role: str, **overrides: str) -> None:
    monkeypatch.setenv(f"GATEWAY_{role}_DSN", "")
    for key, value in {
        "HOST": "db.example.invalid",
        "NAME": role.lower(),
        "USER": f"{role.lower()}_user",
        "PASSWORD": "test $secret @'\\ # value",
        **overrides,
    }.items():
        monkeypatch.setenv(f"GATEWAY_{role}_DB_{key}", value)


def test_legacy_dsns_still_work() -> None:
    settings = Settings.from_env()
    assert settings.management_dsn == "dbname=management user=manager"
    assert settings.execution_dsn == "dbname=business user=reader"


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


def test_rejects_mixed_dsn_and_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GATEWAY_EXECUTION_DB_PORT", "5432")
    with pytest.raises(ValueError, match="GATEWAY_EXECUTION_DSN cannot be combined"):
        Settings.from_env()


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
