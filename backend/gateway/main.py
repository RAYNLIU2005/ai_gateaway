from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Coroutine
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from psycopg import sql
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from gateway import admin, auth, catalog, swagger
from gateway.approvals import oa_approvals, regex_oa
from gateway.bootstrap.middleware import (
    DATABASE_ERRORS,
    RequestBoundary,
    audit_admin_denial,
    denied_input,
    error_response,
)
from gateway.config import Settings
from gateway.db import (
    Services,
    execution_pool,
    management_engine,
    management_pool,
    verify_management_tenant,
)
from gateway.enterprise import access, mcp
from gateway.enterprise import approvals as enterprise_oa
from gateway.enterprise import identity as employee_identity
from gateway.enterprise import records as enterprise_records
from gateway.entrypoints.http import agent as execution
from gateway.errors import ApiError
from gateway.execution import sql_retention
from gateway.grants import reconciliation
from gateway.identity import Directory

log = logging.getLogger("gateway")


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
            # Start the business pool without blocking application startup.
            await business.open()
            app.state.services = Services(
                config,
                Directory(config),
                management,
                business,
                asyncio.Semaphore(config.execution_concurrency),
                orm,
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
                        lambda: reconciliation.refresh(app.state.services),
                    )
                )
                start(enterprise_oa.run(app.state.services, stop_background))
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
    app.include_router(employee_identity.router)
    app.include_router(mcp.router)
    app.include_router(access.router)
    app.include_router(enterprise_records.router)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(execution.router)
    app.include_router(oa_approvals.router)
    app.include_router(swagger.router)

    @app.get("/healthz", include_in_schema=False)
    def live() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/readyz", include_in_schema=False)
    def ready(request: Request) -> dict[str, bool]:
        sv = cast(Services, request.app.state.services)
        with sv.management.connection() as conn:
            conn.execute(
                sql.SQL("SELECT version FROM {}.schema_migrations LIMIT 1").format(
                    sql.Identifier(sv.settings.management_schema)
                )
            )
        return {"ok": True}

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
