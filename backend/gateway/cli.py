from __future__ import annotations

import argparse
import sys
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from .audit import record
from .config import Settings
from .db import management_options, migrate
from .errors import ApiError
from .identity import Directory
from .schemas import ObjectRef


def error_detail(exc: Exception) -> str:
    if isinstance(exc, ApiError):
        detail = exc.message
    elif isinstance(exc, psycopg.Error):
        diagnostic = exc.diag
        fields = [
            getattr(diagnostic, name, None)
            for name in ("message_primary", "message_detail", "message_hint")
        ]
        detail = " | ".join(field for field in fields if field) or str(exc)
        if exc.sqlstate:
            detail = f"SQLSTATE {exc.sqlstate}: {detail}"
    else:
        detail = str(exc)
    return detail or "No further details available"


def main() -> None:
    parser = argparse.ArgumentParser(description="SQL gateway management operations")
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("migrate", help="Apply management schema migrations")
    owner = subcommands.add_parser("bootstrap-owner", help="Register the first OpenLDAP owner")
    owner.add_argument("username")
    registration = subcommands.add_parser(
        "register-object", help="Register a reviewed business object"
    )
    registration.add_argument("schema")
    registration.add_argument("object_name")
    registration.add_argument("kind", choices=("table", "view"))
    subcommands.add_parser(
        "cleanup-sessions", help="Remove expired admin sessions and login windows"
    )
    args = parser.parse_args()
    try:
        settings = Settings.from_env()
        management = conninfo_to_dict(settings.management_dsn)
        app_database = str(management["dbname"])
        if args.command == "cleanup-sessions":
            with psycopg.connect(
                settings.management_dsn, connect_timeout=3, options=management_options(settings)
            ) as conn:
                conn.execute("DELETE FROM admin_sessions WHERE expires_at <= now()")
                conn.execute("DELETE FROM login_rate_limits WHERE expires_at <= now()")
            print("Expired administrator sessions and login windows cleaned")
            return
        if args.command == "migrate":
            migrate(
                settings.management_dsn,
                expected_database=app_database,
                tenant_key=settings.feishu_tenant_key,
                schema_name=settings.management_schema,
            )
            print("Management schema is up to date")
            return
        with psycopg.connect(
            settings.management_dsn,
            row_factory=dict_row,
            connect_timeout=3,
            options=management_options(settings),
        ) as conn:
            who = conn.execute("SELECT current_database() AS db").fetchone()
            if not who or who["db"] != app_database:
                raise ValueError("Setup must use the configured management database")
            conn.execute("SELECT pg_advisory_xact_lock(740617092)")
            if args.command == "bootstrap-owner":
                if conn.execute("SELECT 1 FROM administrators LIMIT 1").fetchone():
                    raise ValueError("Bootstrap is only allowed before the first administrator")
                user = Directory(settings).find_user(args.username)
                if user is None:
                    raise ValueError("Could not uniquely locate the directory administrator")
                owner_id = uuid4().hex
                conn.execute(
                    "INSERT INTO administrators (id,directory_id,entry_uuid,username,role) "
                    "VALUES (%s,%s,%s,%s,'owner')",
                    (owner_id, settings.ldap_directory_id, user.entry_uuid, user.username),
                )
                record(
                    conn,
                    request_id=None,
                    actor="deployment",
                    action="administrator.bootstrapped",
                    resource=owner_id,
                )
            elif args.command == "register-object":
                ref = ObjectRef.model_validate(
                    {"schema": args.schema, "object_name": args.object_name}
                )
                if ref.schema_name.startswith("pg_") or ref.schema_name == "information_schema":
                    raise ValueError("System objects are not eligible for registration")
                conn.execute(
                    "INSERT INTO approved_objects (schema,object_name,kind) VALUES (%s,%s,%s)",
                    (ref.schema_name, ref.object_name, args.kind),
                )
                record(
                    conn,
                    request_id=None,
                    actor="deployment",
                    action="object.registered",
                    resource=f"{ref.schema_name}.{ref.object_name}",
                    details={"kind": args.kind},
                )
        print("Management setup operation succeeded")
    except (ApiError, KeyError, ValueError, psycopg.Error) as exc:
        print(
            f"Management operation failed ({type(exc).__name__}): {error_detail(exc)}",
            file=sys.stderr,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
