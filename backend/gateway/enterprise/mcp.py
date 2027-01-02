"""Stateless JSON response mode of Streamable HTTP. A JSON-RPC ID is never a grant."""

import json
import logging
import time
from typing import Any, cast
from uuid import uuid4

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pglast import fingerprint
from psycopg_pool import PoolTimeout, TooManyRequests
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from ..audit import record
from ..db import Services
from ..errors import ApiError
from ..execution.routes import Admission, run_admitted
from ..execution.sql_policy import SqlPolicyError, prepare_sql
from ..json_input import unique_json_object
from ..schemas import ExecutionResult
from .identity import Principal, authenticate, reject, resource, url
from .tools import MODELS, Discovery, Object, Statement, build, definitions

router = APIRouter()
PROTOCOL = "2025-11-25"
VERSIONS = (PROTOCOL, "2025-06-18", "2025-03-26")
DB_ERRORS = (psycopg.Error, PoolTimeout, TooManyRequests)
log = logging.getLogger("gateway.mcp")


@router.get("/.well-known/oauth-protected-resource/mcp")
@router.get("/.well-known/oauth-protected-resource")
def metadata() -> dict[str, Any]:
    return {
        "resource": resource(),
        "authorization_servers": [url("ISSUER")],
        "scopes_supported": ["gateway.read"],
        "bearer_methods_supported": ["header"],
    }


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


async def invoke(request: Request, who: Principal, name: str, arguments: Any) -> dict[str, Any]:
    sv = cast(Services, request.app.state.services)
    rid = uuid4().hex
    started = time.monotonic()
    # This set belongs to one ASGI worker. Check and reserve without an await.
    # Discovery consumes the same employee slot as SQL. Feishu may use all idle slots.
    active = sv.active_mcp_employees
    capacity = max(1, sv.settings.execution_concurrency // 2)
    busy = who.employee in active or len(active) >= capacity
    if not busy:
        active.add(who.employee)
    try:
        decision = await run_in_threadpool(admit_tool, sv, who, rid, name, arguments, busy=busy)
        if isinstance(decision, dict):
            output = decision
        else:
            admission, query = decision
            result = await run_admitted(sv, rid, admission, query, request, started, finish_tool)
            output = result.model_dump(mode="json")
        output["tool_call_id"] = rid
        return {
            "content": [{"type": "text", "text": json.dumps(output, ensure_ascii=False)}],
            "structuredContent": output,
            "isError": False,
        }
    except (ApiError, *DB_ERRORS) as exc:
        code = exc.code if isinstance(exc, ApiError) else "audit_unavailable"
        log.warning("MCP admission or completion failed call=%s code=%s", rid, code)
        return {
            "isError": True,
            "content": [{"type": "text", "text": json.dumps({"code": code, "tool_call_id": rid})}],
        }
    finally:
        if not busy:
            active.discard(who.employee)


def error(code: int, rpc_id: Any = None, status: int = 200) -> JSONResponse:
    return JSONResponse(
        {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "error": {
                "code": code,
                "message": {
                    -32700: "Parse error",
                    -32600: "Invalid request",
                    -32601: "Method not found",
                    -32602: "Invalid params",
                    -32603: "Internal error",
                }[code],
            },
        },
        status_code=status,
    )


@router.post("/mcp")
async def mcp(request: Request) -> Response:
    sv = cast(Services, request.app.state.services)
    origins = request.headers.getlist("origin")
    if origins and origins != [url("ORIGIN")]:
        return Response(status_code=403)
    headers = request.headers.getlist("authorization")
    try:
        if len(headers) != 1 or not headers[0].lower().startswith("bearer "):
            raise reject()
        who = await run_in_threadpool(authenticate, sv, headers[0][7:])
    except ApiError as exc:
        with sv.management.connection() as conn:
            record(
                conn,
                request_id=request.state.request_id,
                actor="anonymous",
                action="mcp.authentication_denied",
                resource="mcp",
                details={"reason": exc.code},
            )
        if exc.status == 401:
            return Response(
                status_code=401,
                headers={
                    "WWW-Authenticate": f'Bearer resource_metadata="{url("ORIGIN")}/.well-known/oauth-protected-resource/mcp", scope="gateway.read"'
                },
            )
        return Response(status_code=exc.status)
    if request.headers.get("mcp-protocol-version", PROTOCOL) not in VERSIONS:
        return error(-32600, status=400)
    accept = {x.strip().split(";")[0] for x in request.headers.get("accept", "").split(",")}
    if not {"application/json", "text/event-stream"}.issubset(accept):
        return Response(status_code=406)
    try:
        msg = json.loads(await request.body(), object_pairs_hook=unique_json_object)
    except (ValueError, RecursionError):
        return error(-32700, status=400)
    if (
        not isinstance(msg, dict)
        or msg.get("jsonrpc") != "2.0"
        or not isinstance(msg.get("method"), str)
        or msg.keys() - {"jsonrpc", "method", "params", "id"}
    ):
        return error(-32600, status=400)
    method = msg["method"]
    params = msg.get("params", {})
    if "id" not in msg:
        return Response(status_code=202 if method.startswith("notifications/") else 400)
    key = msg["id"]
    if type(key) not in (int, str):
        return error(-32600, status=400)
    if not isinstance(params, dict):
        return error(-32602, key)
    if method == "tools/call":
        if params.keys() - {"arguments", "name", "_meta"} or not isinstance(
            params.get("name"), str
        ):
            return error(-32602, key)
        output = await invoke(request, who, params["name"], params.get("arguments", {}))
    else:
        control = await run_in_threadpool(policy, sv, who)
        if method == "initialize":
            if (
                not isinstance(params.get("protocolVersion"), str)
                or not isinstance(params.get("clientInfo"), dict)
                or not isinstance(params.get("capabilities"), dict)
            ):
                return error(-32602, key)
            version = params["protocolVersion"]
            output = {
                "protocolVersion": version if version in VERSIONS else PROTOCOL,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "Gateway", "version": "1.0.0"},
            }
        elif method == "tools/list":
            output = {"tools": definitions(control["tools"])}
        elif method == "ping":
            output = {}
        else:
            return error(-32601, key)
    return JSONResponse({"jsonrpc": "2.0", "id": key, "result": output})
