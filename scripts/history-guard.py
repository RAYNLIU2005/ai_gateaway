"""Read-only by default. Run with the backend virtualenv and libpq service settings."""

import argparse
import hashlib
import json
import os
from pathlib import Path

import psycopg
from psycopg import sql

MIGRATIONS = sorted(
    p.stem for p in (Path(__file__).resolve().parents[1] / "backend/migrations").glob("*.sql")
)
TABLES = """tenant_binding administrators execution_tokens gateway_apps gateway_app_categories
feishu_subjects feishu_user_mapping approved_objects approvals object_grants sql_requests
sql_request_originals audit_events regex_grant_rules regex_grant_sources regex_grant_requests
settings feishu_group_participants""".split()

# Match migration 039 eligibility. Do not trust unauthenticated denials, infer
# names from current contacts or use identities from another application.
CANDIDATES = """
 SELECT app_id,chat_id,sender_open_id AS open_id,min(created_at) AS first_at,max(created_at) AS last_at
 FROM sql_requests
 WHERE chat_type='group' AND token_id IS NOT NULL AND app_id IS NOT NULL
 AND chat_id IS NOT NULL AND sender_open_id IS NOT NULL
 AND (status <> 'denied' OR error_code IN ('object_not_granted','unsupported_sql'))
 AND tenant_key = (SELECT tenant_key FROM tenant_binding)
 GROUP BY app_id,chat_id,sender_open_id
"""
WRITE = """
 INSERT INTO feishu_group_participants AS p(app_id,chat_id,open_id,first_seen_at,last_seen_at)
 SELECT * FROM candidates
 ON CONFLICT (app_id,chat_id,open_id) DO UPDATE SET
 first_seen_at=least(p.first_seen_at,excluded.first_seen_at),
 last_seen_at=greatest(p.last_seen_at,excluded.last_seen_at)
 WHERE p.first_seen_at>excluded.first_seen_at OR p.last_seen_at<excluded.last_seen_at
"""


def coverage(conn):
    return conn.execute(
        "WITH candidates AS ("
        + CANDIDATES
        + """)
      SELECT count(*) FILTER(WHERE p.open_id IS NULL),
             count(*) FILTER(WHERE p.first_seen_at>c.first_at OR p.last_seen_at<c.last_at)
      FROM candidates c LEFT JOIN feishu_group_participants p USING(app_id,chat_id,open_id)
    """
    ).fetchone()


def manifest(conn, schema, previous=None):
    # Compare only columns present before the upgrade. Keep row contents local.
    out = {}
    for table in TABLES:
        name = table

        def columns(name):
            return [
                r[0]
                for r in conn.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position",
                    (schema, name),
                )
            ]

        cols = columns(name)
        if not cols and name == "settings":
            name = "catalog_settings"
            cols = columns(name)
        if previous is not None and table not in previous:
            continue
        if (
            not cols
            and table in {"gateway_app_categories", "feishu_group_participants"}
            and previous is None
        ):
            continue
        if not cols:
            raise SystemExit("missing table: " + table)
        if previous is not None:
            cols = previous[table]["columns"]
        fields = sql.SQL(",").join(map(sql.Identifier, cols))
        # PostgreSQL does not resolve a result alias inside a COLLATE expression.
        stmt = sql.SQL('SELECT line FROM ({}) q ORDER BY line COLLATE "C"').format(
            sql.SQL("SELECT row_to_json(t)::text AS line FROM (SELECT {} FROM {}) t").format(
                fields, sql.Identifier(name)
            )
        )
        digest = hashlib.sha256()
        count = 0
        with conn.cursor(name="history_rows") as cur:
            cur.execute(stmt)
            for (line,) in cur:
                digest.update(line.encode() + b"\n")
                count += 1
        out[table] = {"columns": cols, "rows": count, "sha256": digest.hexdigest()}
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode", nargs="?", choices=["inspect", "snapshot", "verify", "repair"], default="inspect"
    )
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    write = args.mode == "repair" and args.apply
    if args.apply and not write:
        parser.error("--apply is valid only with repair")
    if args.mode in {"snapshot", "verify"} and not args.manifest:
        parser.error("--manifest required")
    schema = os.environ["GATEWAY_MANAGEMENT_DB_SCHEMA"]
    database = os.environ["GATEWAY_MANAGEMENT_DB_NAME"]
    tenant = os.environ["GATEWAY_FEISHU_TENANT_KEY"]
    if not all([schema, database, tenant, os.getenv("PGSERVICE")]) or database == os.getenv(
        "GATEWAY_EXECUTION_DB_NAME"
    ):
        raise SystemExit("explicit management target required")
    with psycopg.connect("", connect_timeout=5) as conn:
        conn.execute(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"
            if write
            else "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
        conn.execute("SET LOCAL lock_timeout='5s'")
        conn.execute("SET LOCAL statement_timeout='15min'")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        conn.execute("SET LOCAL DateStyle='ISO, YMD'")
        conn.execute(
            sql.SQL("SET LOCAL search_path TO pg_catalog,{},pg_temp").format(sql.Identifier(schema))
        )
        if conn.info.dbname != database or conn.execute(
            "SELECT tenant_key FROM tenant_binding"
        ).fetchall() != [(tenant,)]:
            raise SystemExit("management target mismatch")
        versions = [
            r[0]
            for r in conn.execute(
                'SELECT version FROM schema_migrations ORDER BY version COLLATE "C"'
            )
        ]
        missing = sorted(set(MIGRATIONS) - set(versions))
        print("pending:", missing)
        if (
            versions != MIGRATIONS[: len(versions)]
            or "035_remove_regex_grant_exclusions" not in versions
        ):
            raise SystemExit(
                "unknown, incomplete or pre-035 migration history: rehearse legacy migrations separately"
            )
        if args.mode == "snapshot":
            data = {"schema": schema, "versions": versions, "tables": manifest(conn, schema)}
            with args.manifest.open("x") as stream:
                json.dump(data, stream, indent=2)
            return
        if args.mode == "verify":
            old = json.loads(args.manifest.read_text())
            if (
                old["schema"] != schema
                or versions[: len(old["versions"])] != old["versions"]
                or not old["tables"]
            ):
                raise SystemExit("manifest or migration history mismatch")
            now = manifest(conn, schema, old["tables"])
            changed = [k for k, v in old["tables"].items() if now.get(k) != v]
            if changed:
                raise SystemExit("history mismatch: " + ", ".join(changed))
            print("verified:", len(now), "tables")
            return
        if missing:
            if args.mode == "repair":
                raise SystemExit("run the reviewed migrations first")
            return
        if write:
            conn.execute("SELECT pg_advisory_xact_lock(740617091)")
            conn.execute(
                "LOCK TABLE sql_requests,feishu_group_participants IN SHARE ROW EXCLUSIVE MODE"
            )
        print("missing participants, incomplete windows:", coverage(conn))
        print(
            "missing sender name, missing union snapshot:",
            conn.execute(
                "SELECT count(*) FILTER(WHERE sender_name IS NULL),count(*) FILTER(WHERE sender_union_id IS NULL) FROM sql_requests"
            ).fetchone(),
        )
        if write:
            affected = conn.execute("WITH candidates AS (" + CANDIDATES + ")" + WRITE).rowcount
            if coverage(conn) != (0, 0):
                raise SystemExit("repair incomplete, rolling back")
            print("participant rows changed:", affected)


if __name__ == "__main__":
    os.umask(0o077)
    main()
