from typing import Any

from pglast import fingerprint
from pydantic import ValidationError

from gateway.audit import record
from gateway.contracts.mcp import MODELS, Discovery, Object
from gateway.db import Services
from gateway.enterprise.tools import build
from gateway.errors import ApiError
from gateway.execution.sql_policy import SqlPolicyError, prepare_sql
from gateway.modules.execution.contracts import Admission, Statement
from gateway.modules.identity.contracts import Principal
from gateway.modules.identity.enterprise import reject
from gateway.schemas import ExecutionResult


def policy(sv: Services, who: Principal) -> dict[str, Any]:
    with sv.management.connection() as conn:
        row = conn.execute(
            """SELECT p.* FROM mcp_policy p JOIN enterprise_users u ON u.id=%s
            JOIN enterprise_instances i ON i.employee=u.id AND i.id=%s
            WHERE p.enabled AND u.enabled AND u.directory_active AND i.revoked_at IS NULL AND i.expires_at>now() AND NOT i.web""",
            (who.employee, who.authorization),
        ).fetchone()
        if not row:
            raise ApiError(403, "mcp_disabled", "Access disabled")
        return dict(row)


def admit_tool(
    sv: Services, who: Principal, rid: str, tool: str, arguments: Any, *, busy: bool = False
) -> tuple[Admission, Statement] | dict[str, Any]:
    sites: list[str] = []
    basis: list[str] = []
    statement = None
    failure = None
    listing = None
    version = None
    admission = None
    shape = None
    with sv.management.connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        try:
            control = conn.execute("SELECT * FROM mcp_policy FOR SHARE").fetchone()
            assert control
            version = control["version"]
            if not control["enabled"] or tool not in control["tools"] or tool not in MODELS:
                raise ApiError(403, "tool_disabled", "Tool unavailable")
            if not conn.execute(
                """SELECT 1 FROM enterprise_users u JOIN enterprise_instances i ON i.employee=u.id
              WHERE u.id=%s AND i.id=%s AND u.enabled AND u.directory_active AND u.version=%s
              AND NOT i.web AND i.revoked_at IS NULL AND i.expires_at>now() FOR SHARE""",
                (who.employee, who.authorization, who.version),
            ).fetchone():
                raise reject()
            if busy:
                raise ApiError(429, "mcp_busy", "Enterprise tool capacity reached")
            args = MODELS[tool].model_validate(arguments)
            grants = conn.execute(
                """SELECT schema,object_name,array_agg(id ORDER BY id) ids
              FROM enterprise_access WHERE employee=%s AND source=%s GROUP BY schema,object_name ORDER BY schema,object_name""",
                (who.employee, sv.settings.source_id),
            ).fetchall()
            allowed = {(g["schema"], g["object_name"]): g["ids"] for g in grants}
            if isinstance(args, Discovery):
                items = [
                    {"schema": schema, "table": table, "kind": kind}
                    for schema, table, kind in [
                        (g["schema"], g["object_name"], g["kind"])
                        for g in conn.execute(
                            """SELECT DISTINCT a.schema,a.object_name,o.kind
                   FROM enterprise_access a JOIN approved_objects o USING(schema,object_name)
                   WHERE a.employee=%s AND a.source=%s ORDER BY a.schema,a.object_name""",
                            (who.employee, sv.settings.source_id),
                        )
                    ]
                    if args.schema_name in (None, schema)
                    and args.table in (None, table)
                    and args.search.lower() in (schema + "." + table).lower()
                ]
                listing = {
                    "items": items[args.offset : args.offset + args.limit],
                    "total": len(items),
                    "limit": args.limit,
                    "offset": args.offset,
                    "complete": args.offset + args.limit >= len(items),
                }
            else:
                statement = build(args)
                parsed = prepare_sql(statement.sql, len(statement.parameters))
                refs = set(parsed.references)
                if isinstance(args, Object):
                    refs.add((args.schema_name, args.table))
                sites = [f"{schema}.{table}" for schema, table in sorted(refs)]
                if len(refs) > 64 or not refs.issubset(allowed):
                    raise ApiError(403, "object_denied", "Object unavailable")
                if parsed.metadata_views and (
                    tool == "read_rows" or "describe_table" not in control["tools"]
                ):
                    raise ApiError(403, "metadata_disabled", "Metadata unavailable")
                scope = None
                if parsed.metadata_views:
                    scope = [{"table_schema": s, "table_name": t} for s, t in allowed]
                    refs.update(allowed)
                basis = [str(g) for ref in sorted(refs) for g in allowed[ref]]
                shape = fingerprint(statement.sql)
                admission = Admission(who.authorization, parsed.statement, scope, who.employee)
        except ValidationError:
            failure = ApiError(422, "invalid_arguments", "Invalid arguments")
        except (SqlPolicyError, ValueError, RecursionError, UnicodeError):
            failure = ApiError(422, "unsupported_sql", "Unsupported query")
        except ApiError as exc:
            failure = exc
        status = "denied" if failure else "executing" if statement else "succeeded"
        reason = failure.code if failure else None
        conn.execute(
            """INSERT INTO mcp_calls(id,employee,authorization_id,actor_name,department,client,tool,policy_version,status,error_code,finished_at)
          VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN NULL ELSE clock_timestamp() END)""",
            (
                rid,
                who.employee,
                who.authorization,
                who.name,
                who.department,
                who.client,
                tool if tool in MODELS else "unknown",
                version,
                status,
                reason,
                status == "executing",
            ),
        )
        if statement:
            conn.execute(
                """INSERT INTO enterprise_queries(id,call_id,source,objects,basis,fingerprint,status,error_code,finished_at)
             VALUES(%s,%s,%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN now() END)""",
                (
                    rid,
                    rid,
                    sv.settings.source_id,
                    sites,
                    basis,
                    shape,
                    status,
                    reason,
                    bool(failure),
                ),
            )
            conn.execute(
                "INSERT INTO enterprise_originals(id,ciphertext) VALUES(%s,%s)",
                (rid, sv.settings.sql_original_cipher.encrypt((rid + statement.sql).encode())),
            )
        record(
            conn,
            request_id=rid,
            actor="employee:" + who.employee,
            action="mcp." + status,
            resource=rid,
            details={"code": reason, "policy": version},
        )
    if failure:
        raise failure
    if listing is not None:
        return listing
    assert statement and admission
    return admission, statement


def finish_tool(
    sv: Services,
    rid: str,
    admission: Admission,
    status: str,
    code: str | None,
    result: ExecutionResult | None,
    elapsed: int,
) -> None:
    with sv.management.connection() as conn:
        conn.execute(
            """UPDATE enterprise_queries SET status=%s,error_code=%s,row_count=%s,truncated=%s,elapsed_ms=%s,finished_at=now()
            WHERE id=%s AND status='executing'""",
            (
                status,
                code,
                result.row_count if result else None,
                result.truncated if result else None,
                elapsed,
                rid,
            ),
        )
        conn.execute(
            """UPDATE mcp_calls SET status=%s,error_code=%s,elapsed_ms=%s,finished_at=now() WHERE id=%s AND status='executing'""",
            (status, code, elapsed, rid),
        )
        record(
            conn,
            request_id=rid,
            actor=admission.actor,
            action="mcp." + status,
            resource=rid,
            details={"code": code, "elapsed_ms": elapsed},
        )
