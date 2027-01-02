from __future__ import annotations

import logging
import time
from typing import cast

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPBearer
from psycopg_pool import PoolTimeout, TooManyRequests
from starlette.concurrency import run_in_threadpool

from gateway.db import Services
from gateway.entrypoints.http.execution import run_admitted
from gateway.errors import ApiError
from gateway.modules.audit.agent import finish
from gateway.modules.execution.agent import admit, list_authorized_objects
from gateway.schemas import (
    AuthorizedObjectsQuery,
    AuthorizedObjectsResult,
    ErrorResponse,
    ExecutionCreate,
    ExecutionResult,
)

router = APIRouter(tags=["agent execution"])
EXECUTION_PATH = "/api/sql-executions"
AUTHORIZED_OBJECTS_PATH = "/api/sql-authorized-objects"
agent_bearer = HTTPBearer(auto_error=False, scheme_name="AgentExecutionToken")
log = logging.getLogger("gateway.execution")


# Document the scheme in OpenAPI; admission checks raw headers and audits failures.
@router.post(
    AUTHORIZED_OBJECTS_PATH,
    response_model=AuthorizedObjectsResult,
    responses={
        401: {"model": ErrorResponse, "description": "Execution token is missing or invalid"},
        403: {
            "model": ErrorResponse,
            "description": "Feishu application is outside the token scope",
        },
        413: {"model": ErrorResponse, "description": "Request body exceeds the size limit"},
        415: {"model": ErrorResponse, "description": "Request must use application/json"},
        422: {"model": ErrorResponse, "description": "Request body does not match the schema"},
        503: {"model": ErrorResponse, "description": "Management or audit storage is unavailable"},
    },
    dependencies=[Depends(agent_bearer)],
    description=(
        "List currently registered and authorized tables and views for the verified Feishu "
        "conversation. Does not execute SQL or access the business database."
    ),
)
async def authorized_objects(
    payload: AuthorizedObjectsQuery, request: Request
) -> AuthorizedObjectsResult:
    sv = cast(Services, request.app.state.services)
    rid: str = request.state.request_id
    try:
        return await run_in_threadpool(
            list_authorized_objects, sv, rid, request.headers.getlist("authorization"), payload
        )
    except (psycopg.Error, PoolTimeout, TooManyRequests) as exc:
        log.warning(
            "authorized object discovery unavailable request_id=%s error_type=%s detail=%s",
            rid,
            type(exc).__name__,
            str(exc),
            exc_info=True,
        )
        raise ApiError(
            503, "audit_unavailable", "The authorized object list is unavailable"
        ) from None


@router.post(
    EXECUTION_PATH,
    response_model=ExecutionResult,
    dependencies=[Depends(agent_bearer)],
    description=(
        "Execute one supported read-only SELECT. The restricted information_schema.tables "
        "and information_schema.columns views show metadata only for the current subject's "
        "authorized objects. Every direct business relation still requires an object grant."
    ),
)
async def execute(payload: ExecutionCreate, request: Request) -> ExecutionResult:
    sv = cast(Services, request.app.state.services)
    rid: str = request.state.request_id
    started = time.monotonic()
    try:
        admission = await run_in_threadpool(
            admit, sv, rid, request.headers.getlist("authorization"), payload
        )
    except (psycopg.Error, PoolTimeout, TooManyRequests) as exc:
        log.warning(
            "admission audit unavailable request_id=%s error_type=%s detail=%s",
            rid,
            type(exc).__name__,
            str(exc),
            exc_info=True,
        )
        raise ApiError(
            503, "audit_unavailable", "The request was not sent to the business database"
        ) from None
    return await run_admitted(sv, rid, admission, payload, request, started, finish)
