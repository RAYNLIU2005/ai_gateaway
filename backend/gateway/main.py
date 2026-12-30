from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Coroutine
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, cast
from uuid import uuid4

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from psycopg import sql
from psycopg_pool import PoolTimeout, TooManyRequests
from sqlalchemy.exc import DBAPIError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import (
    admin,
    auth,
    catalog,
    execution,
    oa_approvals,
    regex_grants,
    regex_oa,
    sql_retention,
    swagger,
)
from .audit import record
from .config import Settings
from .db import (
    Services,
    execution_pool,
    management_engine,
    management_pool,
    verify_management_tenant,
)
from .errors import ApiError
from .feishu_user_sync import FeishuContactClient
from .identity import Directory
from .json_input import unique_json_object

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
            await run_in_threadpool(execution.audit_denial, sv, rid, error.code)
        except DATABASE_ERRORS:
            log.warning("denial audit unavailable request_id=%s", rid)
            error = ApiError(
                503, "audit_unavailable", "The request was not sent to the business database"
            )
    elif path == execution.AUTHORIZED_OBJECTS_PATH:
        try:
            await run_in_threadpool(execution.audit_authorized_objects_denial, sv, rid, error.code)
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

        if not scope["path"].startswith("/api/"):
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


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        config = settings or Settings.from_env()
        if config.ldap_plaintext_enabled:
            logging.getLogger(__name__).warning(
                "%s plaintext LDAP enabled: directory Bind credentials are not encrypted.",
                "Production" if config.ldap_allow_plaintext_production else "Development",
            )
        # The driver does not control the public errors or application logs.
        logging.getLogger("psycopg.pool").setLevel(logging.CRITICAL)
        async with AsyncExitStack() as resources:
            management = management_pool(config)
            resources.push_async_callback(run_in_threadpool, management.close)
            business = execution_pool(config)
            resources.push_async_callback(business.close)
            orm = management_engine(management)
            resources.push_async_callback(run_in_threadpool, orm.dispose)
            await run_in_threadpool(management.open, wait=True)
            await run_in_threadpool(
                verify_management_tenant,
                management,
                config.feishu_tenant_key,
                config.management_schema,
            )
            # Fail startup when the business database cannot establish the
            # read-only pool. A live management connection alone is not enough
            # to serve SQL execution requests.
            await business.open(wait=True)
            app.state.services = Services(
                config,
                Directory(config),
                management,
                business,
                asyncio.Semaphore(config.execution_concurrency),
                orm,
                {
                    app_id: FeishuContactClient(app_id, secret)
                    for app_id, secret in config.feishu_mapping_secrets.items()
                },
            )
            stop_background = asyncio.Event()
            workers: list[asyncio.Task[None]] = []

            def start(coro: Coroutine[Any, Any, None]) -> None:
                workers.append(asyncio.create_task(coro))

            try:
                start(
                    catalog.run(
                        config,
                        management,
                        stop_background,
                        lambda: regex_grants.refresh(app.state.services),
                    )
                )
                start(sql_retention.run(management, stop_background))
                start(oa_approvals.run(app.state.services, stop_background))
                start(regex_oa.run(app.state.services, stop_background))
                yield
            finally:
                # One failed poller must not cancel a sibling's in-flight thread/DB work.
                # Join even partially started sets, then report failures before closing pools.
                stop_background.set()
                outcomes = await asyncio.gather(*workers, return_exceptions=True)
                failures = [result for result in outcomes if isinstance(result, BaseException)]
                if failures:
                    raise BaseExceptionGroup("Gateway background worker failure", failures)

    app = FastAPI(
        title="AI Chat SQL Gateway",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.add_middleware(RequestBoundary)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(execution.router)
    app.include_router(oa_approvals.router)
    app.include_router(swagger.router)

    @app.get("/healthz", include_in_schema=False)
    def live() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/readyz", include_in_schema=False)
    async def ready(request: Request) -> JSONResponse:
        sv = cast(Services, request.app.state.services)
        try:
            with sv.management.connection() as conn:
                conn.execute(
                    sql.SQL("SELECT version FROM {}.schema_migrations LIMIT 1").format(
                        sql.Identifier(sv.settings.management_schema)
                    )
                )
            async with sv.execution.connection() as conn:
                await conn.execute("SELECT 1")
        except DATABASE_ERRORS:
            return JSONResponse({"ok": False}, status_code=503)
        return JSONResponse({"ok": True})

    @app.exception_handler(ApiError)
    async def known_error(request: Request, exc: ApiError) -> JSONResponse:
        rid: str = request.state.request_id
        if request.url.path.startswith("/api/admin/") and exc.status == 403:
            try:
                await run_in_threadpool(
                    audit_admin_denial,
                    request.app.state.services,
                    rid,
                    getattr(request.state, "admin_id", None),
                    getattr(request.scope.get("route"), "path", "unmatched"),
                    exc.code,
                )
            except DATABASE_ERRORS:
                log.warning("admin denial audit unavailable request_id=%s", rid)
        return error_response(rid, exc)

    @app.exception_handler(ResponseValidationError)
    async def invalid_response(request: Request, _exc: ResponseValidationError) -> JSONResponse:
        rid: str = request.state.request_id
        log.error("invalid response contract request_id=%s", rid)
        return error_response(rid, ApiError(500, "invalid_response", "The response is unavailable"))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, _exc: RequestValidationError) -> JSONResponse:
        return await denied_input(
            request.app.state.services,
            request.url.path,
            request.state.request_id,
            ApiError(422, "invalid_request", "The request does not match the API schema"),
        )

    @app.exception_handler(HTTPException)
    async def protocol_error(request: Request, exc: HTTPException) -> JSONResponse:
        return error_response(
            request.state.request_id, ApiError(exc.status_code, "http_error", "Request rejected")
        )

    async def database_error(request: Request, _exc: Exception) -> JSONResponse:
        rid = request.state.request_id
        log.warning("management storage unavailable request_id=%s", rid)
        return error_response(
            rid, ApiError(503, "management_unavailable", "Management storage is unavailable")
        )

    for kind in DATABASE_ERRORS:
        app.add_exception_handler(kind, database_error)
    return app


app = create_app()
