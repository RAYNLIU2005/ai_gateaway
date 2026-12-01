import secrets
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any, cast

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from ldap3.core.exceptions import LDAPSocketOpenError

from gateway import auth, identity
from gateway.config import Settings
from gateway.errors import ApiError


@pytest.fixture
def settings() -> Settings:
    return cast(
        Settings,
        SimpleNamespace(
            ldap_uri="ldap://ldap.example.invalid:1389",
            ldap_ca_file=None,
            ldap_plaintext_enabled=False,
            ldap_base_dn="ou=people,dc=example,dc=invalid",
            ldap_bind_dn="cn=lookup,dc=example,dc=invalid",
            ldap_bind_password=secrets.token_urlsafe(16),
            ldap_login_attribute="uid",
            ldap_directory_id="test-directory",
            ldap_timeout_seconds=3,
            session_ttl_seconds=60,
            secure_cookie=True,
            admin_origin="https://admin.example.invalid",
            login_attempts_per_minute=2,
        ),
    )


class LDAPConnection:
    def __init__(self, **kwargs: Any) -> None:
        self.options = kwargs
        self.calls: list[str] = []
        self.result: dict[str, Any] = {}
        self.response: list[dict[str, Any]] = [
            {
                "type": "searchResEntry",
                "dn": "uid=Example,ou=people,dc=example,dc=invalid",
                "attributes": {
                    "entryUUID": ["7e26903c-1ae0-40e0-be8c-f0e03f9a4369"],
                    "uid": ["Example"],
                },
            }
        ]
        self.bind_result = 0
        self.tls_success = True
        self.filter: str | None = None

    def open(self, **kwargs: Any) -> None:
        self.calls.append("open")

    def start_tls(self, **kwargs: Any) -> bool:
        self.calls.append("start_tls")
        return self.tls_success

    def bind(self, **kwargs: Any) -> bool:
        self.calls.append("bind")
        self.result = {"result": self.bind_result}
        return self.bind_result == 0

    def search(self, base: str, search_filter: str, **kwargs: Any) -> bool:
        self.calls.append("search")
        self.filter = search_filter
        self.result = {"result": 0}
        return bool(self.response)

    def unbind(self) -> None:
        self.calls.append("unbind")


@pytest.fixture
def ldap(monkeypatch: pytest.MonkeyPatch) -> list[LDAPConnection]:
    connections: list[LDAPConnection] = []

    def connect(*args: Any, **kwargs: Any) -> LDAPConnection:
        connection = connections.pop(0)
        connection.options.update(kwargs)
        return connection

    monkeypatch.setattr(identity, "Connection", connect)
    return connections


def test_starttls_protects_service_and_user_binds(settings, ldap):
    service, user = LDAPConnection(), LDAPConnection()
    ldap.extend((service, user))

    result = identity.Directory(settings).authenticate("exa(m)ple", secrets.token_urlsafe(16))

    assert result == identity.DirectoryUser("7e26903c-1ae0-40e0-be8c-f0e03f9a4369", "Example")
    assert service.filter == r"(uid=exa\28m\29ple)"
    assert user.options["user"] == service.response[0]["dn"]
    assert service.options["auto_referrals"] is False
    assert service.calls == ["open", "start_tls", "bind", "search", "search", "unbind"]
    assert user.calls == ["open", "start_tls", "bind", "unbind"]


def test_ldaps_uses_verified_tls_without_starttls(settings, ldap):
    settings.ldap_uri = "ldaps://ldap.example.invalid"
    service = LDAPConnection()
    ldap.append(service)
    assert identity.Directory(settings).find_user("example") is not None
    server = service.options["server"]
    assert server.ssl is True
    assert server.tls.validate == identity.ssl.CERT_REQUIRED
    assert service.calls == ["open", "bind", "search", "unbind"]


@pytest.fixture
def plaintext_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in {
        "SQL_ORIGINAL_KEY": Fernet.generate_key().decode(),
        "FEISHU_TENANT_KEY": "tenant_pilot",
        "FEISHU_OA_ENABLED": "false",
        "MANAGEMENT_DB_HOST": "db.example.invalid",
        "MANAGEMENT_DB_NAME": "management",
        "MANAGEMENT_DB_USER": "manager",
        "MANAGEMENT_DB_PASSWORD": "test-only",
        "EXECUTION_DB_HOST": "db.example.invalid",
        "EXECUTION_DB_NAME": "business",
        "EXECUTION_DB_USER": "reader",
        "EXECUTION_DB_PASSWORD": "test-only",
        "ADMIN_ORIGIN": "http://127.0.0.1:5173",
        "SECURE_COOKIE": "false",
        "LDAP_URI": "ldap://ldap.example.invalid:389",
        "LDAP_BASE_DN": "dc=example,dc=invalid",
        "LDAP_BIND_DN": "cn=lookup,dc=example,dc=invalid",
        "LDAP_BIND_PASSWORD": secrets.token_urlsafe(16),
    }.items():
        monkeypatch.setenv(f"GATEWAY_{key}", value)
    monkeypatch.delenv("GATEWAY_LDAP_ALLOW_PLAINTEXT", raising=False)
    monkeypatch.delenv("GATEWAY_LDAP_ALLOW_PLAINTEXT_PRODUCTION", raising=False)


def test_plaintext_requires_explicit_opt_in(plaintext_env: None) -> None:
    assert Settings.from_env().ldap_plaintext_enabled is False


def test_plaintext_skips_tls_for_both_binds(plaintext_env: None, monkeypatch, ldap):
    monkeypatch.setenv("GATEWAY_LDAP_ALLOW_PLAINTEXT", "true")
    service, user = LDAPConnection(), LDAPConnection()
    ldap.extend((service, user))

    assert identity.Directory(Settings.from_env()).authenticate(
        "example", secrets.token_urlsafe(16)
    ) == identity.DirectoryUser("7e26903c-1ae0-40e0-be8c-f0e03f9a4369", "Example")
    assert service.calls == ["open", "bind", "search", "search", "unbind"]
    assert user.calls == ["open", "bind", "unbind"]
    for connection in (service, user):
        server = connection.options["server"]
        assert server.ssl is False
        assert server.tls is None
        assert connection.options["auto_referrals"] is False


@pytest.mark.parametrize(
    "overrides",
    [
        {"LDAP_URI": "ldaps://ldap.example.invalid:636"},
        {"SECURE_COOKIE": "true", "ADMIN_ORIGIN": "https://127.0.0.1:5173"},
        {"SECURE_COOKIE": "true", "ADMIN_ORIGIN": "https://admin.example.invalid"},
    ],
)
def test_plaintext_rejects_incompatible_configuration(plaintext_env: None, monkeypatch, overrides):
    monkeypatch.setenv("GATEWAY_LDAP_ALLOW_PLAINTEXT", "true")
    for key, value in overrides.items():
        monkeypatch.setenv(f"GATEWAY_{key}", value)
    with pytest.raises(ValueError, match="GATEWAY_LDAP_ALLOW_PLAINTEXT"):
        Settings.from_env()


def test_plaintext_rejects_non_loopback_admin_origin(plaintext_env: None, monkeypatch):
    monkeypatch.setenv("GATEWAY_LDAP_ALLOW_PLAINTEXT", "true")
    monkeypatch.setenv("GATEWAY_ADMIN_ORIGIN", "http://admin.example.invalid")
    with pytest.raises(ValueError, match="loopback-only development"):
        Settings.from_env()


def test_plaintext_rejects_invalid_flag(plaintext_env: None, monkeypatch):
    monkeypatch.setenv("GATEWAY_LDAP_ALLOW_PLAINTEXT", "yes")
    with pytest.raises(ValueError, match="GATEWAY_LDAP_ALLOW_PLAINTEXT"):
        Settings.from_env()


@pytest.mark.parametrize(
    ("uri", "secure_cookie"),
    [("ldaps://ldap.example.invalid:636", True), ("ldap://ldap.example.invalid:389", False)],
)
def test_production_plaintext_rejects_incompatible_configuration(
    plaintext_env: None, monkeypatch: pytest.MonkeyPatch, uri: str, secure_cookie: bool
) -> None:
    monkeypatch.setenv("GATEWAY_LDAP_ALLOW_PLAINTEXT_PRODUCTION", "true")
    monkeypatch.setenv("GATEWAY_LDAP_URI", uri)
    if secure_cookie:
        monkeypatch.setenv("GATEWAY_SECURE_COOKIE", "true")
        monkeypatch.setenv("GATEWAY_ADMIN_ORIGIN", "https://admin.example.invalid")
    with pytest.raises(ValueError, match="GATEWAY_LDAP_ALLOW_PLAINTEXT_PRODUCTION"):
        Settings.from_env()


def test_tls_failure_never_binds(settings, ldap):
    service = LDAPConnection()
    service.tls_success = False
    ldap.append(service)
    with pytest.raises(ApiError, match="directory"):
        identity.Directory(settings).find_user("example")
    assert service.calls == ["open", "start_tls", "unbind"]


@pytest.mark.parametrize("mode", ["none", "multiple", "missing_uuid"])
def test_only_one_identifiable_entry_can_bind(settings, ldap, mode):
    service = LDAPConnection()
    if mode == "none":
        service.response.clear()
    elif mode == "multiple":
        service.response *= 2
    else:
        service.response[0]["attributes"].pop("entryUUID")
    ldap.append(service)
    assert identity.Directory(settings).authenticate("example", secrets.token_urlsafe(16)) is None
    assert not ldap


def test_empty_password_does_not_open_ldap(settings, ldap):
    assert identity.Directory(settings).authenticate("example", "") is None


def test_only_invalid_credentials_is_an_authentication_denial(settings, ldap):
    user = LDAPConnection()
    user.bind_result = 49
    ldap.extend((LDAPConnection(), user))
    assert identity.Directory(settings).authenticate("example", secrets.token_urlsafe(16)) is None

    service = LDAPConnection()
    service.bind_result = 49
    ldap.append(service)
    with pytest.raises(ApiError, match="directory"):
        identity.Directory(settings).find_user("example")


def test_directory_errors_do_not_echo_underlying_message(settings, ldap, monkeypatch):
    service = LDAPConnection()
    ldap.append(service)
    sensitive = secrets.token_urlsafe(16)

    def broken(**kwargs: Any) -> None:
        raise LDAPSocketOpenError(sensitive)

    monkeypatch.setattr(service, "open", broken)
    with pytest.raises(ApiError) as error:
        identity.Directory(settings).find_user("example")
    assert sensitive not in str(error.value)
    assert error.value.__suppress_context__
    assert service.calls == ["unbind"]


@pytest.fixture
def client(settings) -> Iterator[TestClient]:
    app = FastAPI()
    app.state.services = SimpleNamespace(settings=settings)
    app.include_router(auth.router)

    @app.exception_handler(ApiError)
    async def error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"error": {"code": exc.code}}, status_code=exc.status)

    with TestClient(app, base_url=settings.admin_origin) as http:
        yield http


def test_invalid_login_body_does_not_echo_credentials(client):
    secret = secrets.token_urlsafe(24)
    response = client.post("/api/admin/auth/login", json={"username": False, "password": [secret]})
    assert response.status_code == 422
    assert secret not in response.text


def test_login_rejects_foreign_origin_before_using_services(client):
    response = client.post(
        "/api/admin/auth/login",
        headers={"Origin": "https://foreign.example.invalid"},
        json={"username": "example", "password": secrets.token_urlsafe(24)},
    )
    assert response.status_code == 403


def test_csrf_is_bound_to_session():
    token = secrets.token_urlsafe(32)
    csrf = auth._csrf_token(token)
    assert auth._csrf_token(token) == csrf
    assert auth._token_hash(token) != csrf
    assert auth._csrf_token(secrets.token_urlsafe(32)) != csrf
    assert auth._token_hash(csrf) != csrf


@pytest.mark.parametrize("supplied", [None, "another-session", "é"])
def test_mutating_admin_rejects_bad_csrf(settings, monkeypatch, supplied):
    admin = auth.Admin("admin-test", "example", "reviewer", "csrf-value")
    monkeypatch.setattr(auth, "current_admin", lambda request: admin)
    headers = [(b"origin", settings.admin_origin.encode())]
    if supplied is not None:
        headers.append((b"x-csrf-token", supplied.encode("latin-1")))
    request = Request(
        {
            "type": "http",
            "headers": headers,
            "app": SimpleNamespace(
                state=SimpleNamespace(services=SimpleNamespace(settings=settings))
            ),
        }
    )
    with pytest.raises(ApiError) as error:
        auth.mutating_admin(request)
    assert error.value.status == 403


def test_reassigned_dn_does_not_inherit_previous_identity(settings, ldap, monkeypatch):
    service = LDAPConnection()
    search = service.search

    def replace_after_bind(*args: Any, **kwargs: Any) -> bool:
        if "search" in service.calls:
            service.response[0]["attributes"]["entryUUID"] = [
                "ed84243a-7b22-44ea-bba6-91e3c171b429"
            ]
        return search(*args, **kwargs)

    monkeypatch.setattr(service, "search", replace_after_bind)
    ldap.extend((service, LDAPConnection()))
    assert identity.Directory(settings).authenticate("example", secrets.token_urlsafe(16)) is None


def test_rate_limited_request_does_not_contact_directory(client, settings, monkeypatch):
    monkeypatch.setattr(auth, "_consume_login_attempt", lambda request, services: False)
    response = client.post(
        "/api/admin/auth/login",
        headers={"Origin": settings.admin_origin},
        json={"username": "example", "password": secrets.token_urlsafe(24)},
    )
    assert response.status_code == 429
    assert "set-cookie" not in response.headers
