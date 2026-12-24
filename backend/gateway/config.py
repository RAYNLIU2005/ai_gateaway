from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from psycopg import Error as PsycopgError
from psycopg.conninfo import conninfo_to_dict, make_conninfo


@dataclass(frozen=True, slots=True)
class FeishuOASettings:
    app_id: str
    app_secret: str = field(repr=False)
    approval_code: str
    reason_widget_id: str
    details_widget_id: str
    object_widget_id: str
    poll_seconds: int = 30

    def __post_init__(self) -> None:
        widgets = (self.reason_widget_id, self.details_widget_id, self.object_widget_id)
        if not (
            re.fullmatch(r"cli_[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*", self.app_id)
            and self.app_secret
            and re.fullmatch(
                r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", self.approval_code
            )
            and len(set(widgets)) == 3
            and all(re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", widget) for widget in widgets)
            and 5 <= self.poll_seconds <= 3600
        ):
            raise ValueError("Invalid Feishu OA configuration")


def validate_management_schema(schema: str) -> None:
    if (
        not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", schema)
        or schema.startswith("pg_")
        or schema == "information_schema"
    ):
        raise ValueError("Invalid GATEWAY_MANAGEMENT_DB_SCHEMA")


@dataclass(frozen=True, slots=True)
class Settings:
    management_dsn: str = field(repr=False)
    execution_dsn: str = field(repr=False)
    admin_origin: str
    ldap_uri: str
    ldap_base_dn: str
    ldap_bind_dn: str
    ldap_bind_password: str = field(repr=False)
    sql_original_key: str = field(repr=False)
    feishu_tenant_key: str
    sql_original_cipher: Fernet = field(init=False, repr=False, compare=False)
    management_schema: str = "public"
    ldap_ca_file: str | None = None
    ldap_allow_plaintext: bool = False
    ldap_allow_plaintext_production: bool = False
    ldap_login_attribute: str = "uid"
    ldap_directory_id: str = "department"
    source_id: str = "department"
    ldap_timeout_seconds: int = 3
    session_ttl_seconds: int = 3600
    login_attempts_per_minute: int = 12
    secure_cookie: bool = True
    max_body_bytes: int = 65536
    max_rows: int = 200
    max_result_bytes: int = 262144
    execution_timeout_ms: int = 3000
    execution_concurrency: int = 4
    management_pool_size: int = 6
    swagger_ui_enabled: bool = False
    catalog_sync_interval_seconds: int = 900
    feishu_oa: FeishuOASettings | None = None
    regex_grant_schemas: tuple[str, ...] = ()
    regex_grant_oa_enabled: bool = False
    app_registry_required: bool = False
    feishu_mapping_apps: tuple[str, ...] = ()
    feishu_mapping_secrets: dict[str, str] = field(default_factory=dict, repr=False)

    feishu_app_secret_key: str | None = field(default=None, repr=False)
    feishu_app_secret_cipher: Fernet | None = field(
        init=False, default=None, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if self.feishu_app_secret_key is not None:
            try:
                object.__setattr__(
                    self, "feishu_app_secret_cipher", Fernet(self.feishu_app_secret_key)
                )
            except (ValueError, TypeError):
                raise ValueError("Invalid GATEWAY_FEISHU_APP_SECRET_KEY") from None
        validate_management_schema(self.management_schema)
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", self.feishu_tenant_key):
            raise ValueError("Invalid GATEWAY_FEISHU_TENANT_KEY")
        if self.feishu_mapping_apps:
            if len(set(self.feishu_mapping_apps)) != len(self.feishu_mapping_apps) or any(
                not re.fullmatch(r"cli_[A-Za-z0-9_-]{1,124}", app)
                for app in self.feishu_mapping_apps
            ):
                raise ValueError("Invalid Feishu user mapping application allowlist")
        if self.feishu_mapping_secrets.keys() != set(self.feishu_mapping_apps) or not all(
            self.feishu_mapping_secrets.values()
        ):
            raise ValueError("Each Feishu mapping app requires its own contact API secret")
        if self.regex_grant_oa_enabled and self.feishu_oa is None:
            raise ValueError("Regex grant OA requires Feishu OA")
        if len(set(self.regex_grant_schemas)) != len(self.regex_grant_schemas) or any(
            not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", name)
            or name.startswith("pg_")
            or name == "information_schema"
            for name in self.regex_grant_schemas
        ):
            raise ValueError("Invalid GATEWAY_REGEX_GRANT_SCHEMAS")
        try:
            object.__setattr__(self, "sql_original_cipher", Fernet(self.sql_original_key))
        except (ValueError, TypeError):
            raise ValueError("Invalid GATEWAY_SQL_ORIGINAL_KEY") from None
        try:
            management = conninfo_to_dict(self.management_dsn)
            execution = conninfo_to_dict(self.execution_dsn)
            origin = urlsplit(self.admin_origin)
            ldap = urlsplit(self.ldap_uri)
            _ports = (origin.port, ldap.port)  # Reject invalid port syntax.
        except (ValueError, PsycopgError):
            raise ValueError("Invalid connection or origin configuration") from None
        if (
            not management.get("dbname")
            or not execution.get("dbname")
            or management["dbname"] == execution["dbname"]
            or not management.get("user")
            or not execution.get("user")
            or management["user"] == execution["user"]
        ):
            raise ValueError("Management and execution require distinct database and role names")
        if (
            origin.scheme not in {"http", "https"}
            or not origin.hostname
            or origin.username is not None
            or origin.path
            or origin.query
            or origin.fragment
            or (self.secure_cookie and origin.scheme != "https")
            or (not self.secure_cookie and origin.hostname not in {"localhost", "127.0.0.1", "::1"})
        ):
            raise ValueError("Use an explicit HTTPS admin origin (or loopback-only development)")
        if (
            ldap.scheme not in {"ldap", "ldaps"}
            or not ldap.hostname
            or ldap.username is not None
            or ldap.path
            or ldap.query
            or ldap.fragment
            or not self.ldap_base_dn
            or not self.ldap_bind_dn
            or not self.ldap_bind_password
            or not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,63}", self.ldap_login_attribute)
        ):
            raise ValueError("Invalid OpenLDAP service configuration")
        if self.ldap_allow_plaintext and (ldap.scheme != "ldap" or self.secure_cookie):
            raise ValueError(
                "GATEWAY_LDAP_ALLOW_PLAINTEXT requires ldap:// and loopback-only development "
                "(GATEWAY_SECURE_COOKIE=false)"
            )
        if self.ldap_allow_plaintext_production and (
            ldap.scheme != "ldap" or not self.secure_cookie
        ):
            raise ValueError(
                "GATEWAY_LDAP_ALLOW_PLAINTEXT_PRODUCTION requires ldap:// and Secure Cookies"
            )
        if not (
            1 <= self.ldap_timeout_seconds <= 10
            and 60 <= self.session_ttl_seconds <= 86400
            and 1 <= self.login_attempts_per_minute <= 120
            and 4096 <= self.max_body_bytes <= 1048576
            and 1 <= self.max_rows <= 10000
            and 1024 <= self.max_result_bytes <= 10485760
            and 100 <= self.execution_timeout_ms <= 30000
            and 1 <= self.execution_concurrency <= 16
            and 1 <= self.management_pool_size <= 32
            and 1 <= self.catalog_sync_interval_seconds <= 86400
        ):
            raise ValueError("One or more gateway limits are out of range")

    @property
    def ldap_plaintext_enabled(self) -> bool:
        return self.ldap_allow_plaintext or self.ldap_allow_plaintext_production

    @classmethod
    def from_env(cls) -> Settings:
        def require(name: str) -> str:
            value = os.getenv(name)
            if not value:
                raise ValueError(f"Missing required setting {name}")
            return value

        def number(name: str, default: int) -> int:
            try:
                return int(os.getenv(name, str(default)))
            except ValueError:
                raise ValueError(f"Invalid integer setting {name}") from None

        def boolean(name: str, default: str) -> bool:
            value = os.getenv(name, default)
            if value not in {"true", "false"}:
                raise ValueError(f"{name} must be true or false")
            return value == "true"

        def database_dsn(role: str) -> str:
            prefix = f"GATEWAY_{role}_DB_"
            port = os.getenv(prefix + "PORT") or "5432"
            if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
                raise ValueError(f"Invalid port setting {prefix}PORT")
            sslmode = os.getenv(prefix + "SSLMODE") or "verify-full"
            if sslmode not in {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}:
                raise ValueError(f"Invalid TLS setting {prefix}SSLMODE")
            options = {
                "host": require(prefix + "HOST"),
                "port": port,
                "dbname": require(prefix + "NAME"),
                "user": require(prefix + "USER"),
                "password": require(prefix + "PASSWORD"),
                "sslmode": sslmode,
            }
            if root_cert := os.getenv(prefix + "SSLROOTCERT"):
                options["sslrootcert"] = root_cert
            try:
                return make_conninfo(**options)
            except (ValueError, PsycopgError):
                raise ValueError(f"Invalid {role.lower()} database configuration") from None

        oa = None
        if boolean("GATEWAY_FEISHU_OA_ENABLED", "false"):
            oa = FeishuOASettings(
                app_id=require("GATEWAY_FEISHU_APP_ID"),
                app_secret=require("GATEWAY_FEISHU_APP_SECRET"),
                approval_code=require("GATEWAY_FEISHU_APPROVAL_CODE"),
                reason_widget_id=require("GATEWAY_FEISHU_APPROVAL_REASON_WIDGET_ID"),
                details_widget_id=require("GATEWAY_FEISHU_APPROVAL_DETAILS_WIDGET_ID"),
                object_widget_id=require("GATEWAY_FEISHU_APPROVAL_OBJECT_WIDGET_ID"),
                poll_seconds=number("GATEWAY_FEISHU_OA_POLL_SECONDS", 30),
            )
        mapping_apps = tuple(
            value.strip()
            for value in os.getenv("GATEWAY_FEISHU_MAPPING_APPS", "").split(",")
            if value.strip()
        )
        return cls(
            feishu_oa=oa,
            app_registry_required=boolean("GATEWAY_APP_REGISTRY_REQUIRED", "false"),
            regex_grant_oa_enabled=boolean("GATEWAY_REGEX_GRANT_OA_ENABLED", "false"),
            regex_grant_schemas=tuple(
                value.strip()
                for value in os.getenv("GATEWAY_REGEX_GRANT_SCHEMAS", "").split(",")
                if value.strip()
            ),
            feishu_tenant_key=require("GATEWAY_FEISHU_TENANT_KEY"),
            feishu_mapping_apps=mapping_apps,
            feishu_app_secret_key=os.getenv("GATEWAY_FEISHU_APP_SECRET_KEY") or None,
            feishu_mapping_secrets={
                app: require(f"GATEWAY_FEISHU_MAPPING_APP_SECRET_{app}") for app in mapping_apps
            },
            management_dsn=database_dsn("MANAGEMENT"),
            management_schema=os.getenv("GATEWAY_MANAGEMENT_DB_SCHEMA", "public"),
            execution_dsn=database_dsn("EXECUTION"),
            admin_origin=require("GATEWAY_ADMIN_ORIGIN"),
            ldap_uri=require("GATEWAY_LDAP_URI"),
            ldap_base_dn=require("GATEWAY_LDAP_BASE_DN"),
            ldap_bind_dn=require("GATEWAY_LDAP_BIND_DN"),
            ldap_bind_password=require("GATEWAY_LDAP_BIND_PASSWORD"),
            sql_original_key=require("GATEWAY_SQL_ORIGINAL_KEY"),
            ldap_ca_file=os.getenv("GATEWAY_LDAP_CA_FILE"),
            ldap_login_attribute=os.getenv("GATEWAY_LDAP_LOGIN_ATTRIBUTE", "uid"),
            ldap_directory_id=os.getenv("GATEWAY_LDAP_DIRECTORY_ID", "department"),
            source_id=os.getenv("GATEWAY_SOURCE_ID", "department"),
            secure_cookie=boolean("GATEWAY_SECURE_COOKIE", "true"),
            swagger_ui_enabled=boolean("GATEWAY_SWAGGER_UI_ENABLED", "false"),
            ldap_allow_plaintext=boolean("GATEWAY_LDAP_ALLOW_PLAINTEXT", "false"),
            ldap_allow_plaintext_production=boolean(
                "GATEWAY_LDAP_ALLOW_PLAINTEXT_PRODUCTION", "false"
            ),
            ldap_timeout_seconds=number("GATEWAY_LDAP_TIMEOUT_SECONDS", 3),
            session_ttl_seconds=number("GATEWAY_SESSION_TTL_SECONDS", 3600),
            login_attempts_per_minute=number("GATEWAY_LOGIN_ATTEMPTS_PER_MINUTE", 12),
            max_body_bytes=number("GATEWAY_MAX_BODY_BYTES", 65536),
            max_rows=number("GATEWAY_MAX_ROWS", 200),
            max_result_bytes=number("GATEWAY_MAX_RESULT_BYTES", 262144),
            execution_timeout_ms=number("GATEWAY_EXECUTION_TIMEOUT_MS", 3000),
            execution_concurrency=number("GATEWAY_EXECUTION_CONCURRENCY", 4),
            management_pool_size=number("GATEWAY_MANAGEMENT_POOL_SIZE", 6),
            catalog_sync_interval_seconds=number("GATEWAY_CATALOG_SYNC_INTERVAL_SECONDS", 900),
        )
