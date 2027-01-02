from __future__ import annotations

import json
import logging
import time
from typing import cast
from uuid import uuid4

import psycopg
from psycopg_pool import PoolTimeout, TooManyRequests
from sqlalchemy.exc import DBAPIError
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from gateway.audit import record
from gateway.db import (
    Services,
)
from gateway.entrypoints.http import agent as execution
from gateway.errors import ApiError
from gateway.modules.audit import agent as agent_audit
from gateway.shared.utils.json import unique_json_object

log = logging.getLogger("gateway")
DATABASE_ERRORS = (psycopg.Error, DBAPIError, PoolTimeout, TooManyRequests)


def error_response(request_id: str, error: ApiError) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if error.code == "invalid_execution_token" else {}
    return JSONResponse(
        {"error": {"code": error.code, "message": error.message, "request_id": request_id}},
        status_code=error.status,
        headers=headers,
    )


async def denied_input(sv: Services, path: str, rid: str, error: ApiError) -> JSONResponse:
    if path == execution.EXECUTION_PATH:
        try:
            await run_in_threadpool(agent_audit.audit_denial, sv, rid, error.code)
        except DATABASE_ERRORS:
            log.warning("denial audit unavailable request_id=%s", rid)
            error = ApiError(
                503, "audit_unavailable", "The request was not sent to the business database"
            )
    elif path == execution.AUTHORIZED_OBJECTS_PATH:
        try:
            await run_in_threadpool(
                agent_audit.audit_authorized_objects_denial, sv, rid, error.code
            )
        except DATABASE_ERRORS:
            log.warning("authorized object denial audit unavailable request_id=%s", rid)
            error = ApiError(503, "audit_unavailable", "The authorized object list is unavailable")
    return error_response(rid, error)


def reject_constant(_value: str) -> None:
    raise ValueError("Non-standard JSON number")


def audit_admin_denial(sv: Services, rid: str, actor: str | None, route: str, code: str) -> None:
    with sv.management.connection() as conn:
        record(
            conn,
            request_id=rid,
            actor=f"administrator:{actor}" if actor else "unknown",
            action="admin.denied",
            resource=route,
            details={"reason": code},
        )


class RequestBoundary:
    """Generate trace IDs and enforce the size limit before JSON parsing."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rid = uuid4().hex
        scope.setdefault("state", {})["request_id"] = rid
        started = time.monotonic()

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers: list[tuple[bytes, bytes]] = message.get("headers", [])
                message["headers"] = [
                    *headers,
                    (b"cache-control", b"no-store"),
                    (b"x-request-id", rid.encode("ascii")),
                    (b"x-content-type-options", b"nosniff"),
                ]
                route = getattr(scope.get("route"), "path", "unmatched")
                log.info(
                    "request_id=%s route=%s status=%s elapsed_ms=%s",
                    rid,
                    route,
                    message["status"],
                    int((time.monotonic() - started) * 1000),
                )
            await send(message)

        if not scope["path"].startswith("/api/") and scope["path"] != "/mcp":
            await self.app(scope, receive, with_headers)
            return

        method = scope["method"]
        sv = cast(Services, scope["app"].state.services)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            part: bytes = message.get("body", b"")
            if len(body) + len(part) > sv.settings.max_body_bytes:
                response = await denied_input(
                    sv,
                    scope["path"],
                    rid,
                    ApiError(413, "request_too_large", "Request exceeds the body size limit"),
                )
                await response(scope, receive, with_headers)
                return
            body.extend(part)
            if not message.get("more_body", False):
                break
        if body or method in {"POST", "PUT", "PATCH"} and scope["path"] != "/api/admin/auth/logout":
            media = [
                v.lower().split(b";", 1)[0].strip()
                for k, v in scope["headers"]
                if k == b"content-type"
            ]
            if media != [b"application/json"]:
                response = await denied_input(
                    sv,
                    scope["path"],
                    rid,
                    ApiError(415, "unsupported_media_type", "Use application/json"),
                )
                await response(scope, receive, with_headers)
                return
        if body:
            try:
                json.loads(
                    body.decode("utf-8"),
                    object_pairs_hook=unique_json_object,
                    parse_constant=reject_constant,
                )
            except (ValueError, RecursionError):
                response = await denied_input(
                    sv,
                    scope["path"],
                    rid,
                    ApiError(422, "invalid_request", "Invalid or ambiguous JSON request"),
                )
                await response(scope, receive, with_headers)
                return
        delivered = False

        async def receive_buffered() -> Message:
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, receive_buffered, with_headers)
