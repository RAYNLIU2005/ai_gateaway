"""Stateless JSON response mode of Streamable HTTP. A JSON-RPC ID is never a grant."""

import json
import logging
import time
from typing import Any, cast
from uuid import uuid4

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from psycopg_pool import PoolTimeout, TooManyRequests
from starlette.concurrency import run_in_threadpool

from gateway.audit import record
from gateway.db import Services
from gateway.enterprise.identity import Principal, authenticate, reject, resource, url
from gateway.enterprise.tools import definitions
from gateway.entrypoints.http.execution import run_admitted
from gateway.errors import ApiError
from gateway.modules.execution.enterprise import admit_tool, finish_tool, policy
from gateway.shared.utils.json import unique_json_object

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
            result = await run_admitted(
                sv,
                rid,
                admission,
                query,
                request,
                started,
                finish_tool,
            )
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
