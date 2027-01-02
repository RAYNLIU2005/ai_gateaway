from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import math
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from datetime import time as sql_time
from decimal import Decimal
from typing import Any, Protocol, cast
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPBearer
from pglast import fingerprint
from psycopg import AsyncRawServerCursor, Connection
from psycopg.errors import QueryCanceled
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout, TooManyRequests
from starlette.concurrency import run_in_threadpool

from ..audit import record
from ..db import Services
from ..errors import ApiError
from ..feishu.app_secret import open_app_secret
from ..feishu.contacts import (
    FeishuContactClient,
    mapped_union_id,
    observe_participant,
    register_group,
    register_mapping,
    sender_snapshot,
)
from ..schemas import (
    AppCapability,
    ApprovedObject,
    AuthorizedObjectsQuery,
    AuthorizedObjectsResult,
    ErrorResponse,
    ExecutionCreate,
    ExecutionResult,
    FeishuContext,
)
from .app_registry import check_app
from .personal_access import GrantSubject, grant_subject
from .sql_policy import SqlPolicyError, prepare_sql

router = APIRouter(tags=["agent execution"])
EXECUTION_PATH = "/api/sql-executions"
AUTHORIZED_OBJECTS_PATH = "/api/sql-authorized-objects"
POLICY_VERSION = "postgres17-mvp-5"
agent_bearer = HTTPBearer(auto_error=False, scheme_name="AgentExecutionToken")
TOKEN = re.compile(r"(?i:Bearer) (qgw_[A-Za-z0-9_-]{43})\Z")
log = logging.getLogger("gateway.execution")
Conn = Connection[dict[str, Any]]


@dataclass(slots=True)
class Admission:
    token_id: str
    statement: str = field(repr=False)
    metadata_scope: list[dict[str, str]] | None = field(repr=False)
    employee_id: str | None = None

    @property
    def actor(self) -> str:
        return f"enterprise:{self.employee_id}" if self.employee_id else f"agent:{self.token_id}"


def audit_denial(sv: Services, request_id: str, code: str) -> None:
    with sv.management.connection() as conn:
        conn.execute(
            "INSERT INTO sql_requests (request_id,status,error_code,finished_at) "
            "VALUES (%s,'denied',%s,now())",
            (request_id, code),
        )
        record(
            conn,
            request_id=request_id,
            actor="unknown",
            action="sql.denied",
            resource=request_id,
            details={"reason": code},
        )


def write_admission(
    conn: Conn,
    rid: str,
    token: dict[str, Any] | None,
    ctx: FeishuContext | None,
    tenant_key: str,
    source: str | None,
    shape: str | None,
    grants: list[str],
    metadata_views: frozenset[str],
    error: ApiError | None,
    subject: GrantSubject | None,
) -> None:
    token_id = token["id"] if token else None
    name, union_id = sender_snapshot(conn, ctx) if ctx else (None, None)
    conn.execute(
        """
        INSERT INTO sql_requests (request_id, agent_name, token_id, app_id, tenant_key, chat_type,
                                  chat_id, sender_open_id, sender_name, sender_union_id, message_id, source_id, sql_fingerprint,
                                  policy_version, grant_ids, status, error_code, finished_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, CASE WHEN %s::boolean THEN now() ELSE NULL END)
        """,
        (
            rid,
            token["name"] if token else None,
            token_id,
            ctx.app_id if ctx else None,
            tenant_key if ctx else None,
            ctx.chat_type if ctx else None,
            ctx.chat_id if ctx else None,
            ctx.sender_open_id if ctx else None,
            name,
            union_id,
            ctx.message_id if ctx else None,
            source,
            shape,
            POLICY_VERSION,
            Jsonb(grants),
            "denied" if error else "executing",
            error.code if error else None,
            error is not None,
        ),
    )
    details: dict[str, Any] = {"policy_version": POLICY_VERSION, "tool": "query_sql"}
    if error:
        details["reason"] = error.code
    if ctx is not None:
        subject_type, subject_id = ctx.subject()
        details.update({"subject_type": subject_type, "subject_id": subject_id})
    if subject is not None and subject.union_id is not None:
        details["union_id"] = subject.union_id
        details["subject_id"] = subject.subject_id
    if grants:
        details["grant_ids"] = grants
    if metadata_views:
        details["metadata_views"] = sorted(metadata_views)
    record(
        conn,
        request_id=rid,
        actor=f"agent:{token_id}" if token_id else "unknown",
        action="sql.denied" if error else "sql.admitted",
        resource=rid,
        details=details,
    )


def resolve_grants(
    conn: Conn, subject: GrantSubject, refs: frozenset[tuple[str, str]]
) -> list[str]:
    ids: list[str] = []
    for schema, name in sorted(refs):
        if subject.union_id is None:
            row = conn.execute(
                """
                SELECT g.id FROM object_grants g
                JOIN approved_objects o ON o.schema=g.schema AND o.object_name=g.object_name
                WHERE g.subject_type=%s AND g.subject_id=%s
                  AND g.schema=%s AND g.object_name=%s AND g.revoked_at IS NULL
                """,
                (subject.kind, subject.subject_id, schema, name),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT g.id FROM object_grants g
                JOIN feishu_user_mapping m
                  ON m.union_id=%s AND m.disabled_at IS NULL
                JOIN approved_objects o ON o.schema=g.schema AND o.object_name=g.object_name
                WHERE g.subject_type='person' AND g.subject_id IN (m.union_id, m.open_id)
                  AND g.schema=%s AND g.object_name=%s AND g.revoked_at IS NULL
                ORDER BY g.subject_id, g.id
                LIMIT 1
                """,
                (subject.union_id, schema, name),
            ).fetchone()
        if row is None:
            raise ApiError(
                403, "object_not_granted", "At least one referenced object is not authorized"
            )
        ids.append(row["id"])
    return ids


def effective_objects(conn: Conn, subject: GrantSubject) -> list[dict[str, Any]]:
    if subject.union_id is None:
        return conn.execute(
            """
            SELECT o.schema, o.object_name, o.kind FROM object_grants AS g
            JOIN approved_objects AS o ON o.schema = g.schema AND o.object_name = g.object_name
            WHERE g.subject_type=%s AND g.subject_id=%s
              AND g.revoked_at IS NULL
              AND lower(left(o.schema COLLATE pg_catalog."C", 3)) <> 'pg_'
              AND lower(o.schema COLLATE pg_catalog."C") <> 'information_schema'
            ORDER BY o.schema, o.object_name
            """,
            (subject.kind, subject.subject_id),
        ).fetchall()
    return conn.execute(
        """
        SELECT DISTINCT o.schema, o.object_name, o.kind FROM object_grants AS g
        JOIN feishu_user_mapping m
          ON m.union_id=%s AND m.disabled_at IS NULL
        JOIN approved_objects AS o ON o.schema = g.schema AND o.object_name = g.object_name
        WHERE g.subject_type='person' AND g.subject_id IN (m.union_id, m.open_id)
          AND g.revoked_at IS NULL
          AND lower(left(o.schema COLLATE pg_catalog."C", 3)) <> 'pg_'
          AND lower(o.schema COLLATE pg_catalog."C") <> 'information_schema'
        ORDER BY o.schema, o.object_name
        """,
        (subject.union_id,),
    ).fetchall()


def metadata_scope(conn: Conn, subject: GrantSubject) -> list[dict[str, str]]:
    return [
        {"table_schema": row["schema"], "table_name": row["object_name"]}
        for row in effective_objects(conn, subject)
    ]


def lookup_agent_token(conn: Conn, authorization: list[str]) -> dict[str, Any] | None:
    match = TOKEN.fullmatch(authorization[0]) if len(authorization) == 1 else None
    if not match:
        return None
    digest = hashlib.sha256(match[1].encode("ascii")).hexdigest()
    return conn.execute(
        "SELECT id,name,app_id FROM execution_tokens "
        "WHERE token_hash=%s AND revoked_at IS NULL AND expires_at > now()",
        (digest,),
    ).fetchone()


def require_agent_scope(
    token: dict[str, Any] | None, *, app_id: str | None = None
) -> dict[str, Any]:
    if token is None:
        raise ApiError(401, "invalid_execution_token", "A valid execution token is required")
    if app_id is not None and token["app_id"] != app_id:
        raise ApiError(403, "source_scope_mismatch", "Source is outside the token scope")
    return token


def sync_feishu_subject(
    sv: Services,
    rid: str,
    authorization: list[str],
    ctx: FeishuContext,
    capability: AppCapability | None,
) -> ApiError | None:
    try:
        with sv.management.connection() as conn:
            token = lookup_agent_token(conn, authorization)
            if token is None or token["app_id"] != ctx.app_id:
                return None  # The admission path records the denial.
            credential = conn.execute(
                "SELECT app_secret_ciphertext FROM gateway_apps WHERE app_id=%s",
                (ctx.app_id,),
            ).fetchone()
            ciphertext = credential["app_secret_ciphertext"] if credential else None
            if capability is not None:
                check_app(conn, sv.settings, ctx, capability)
            refresh = ctx.chat_type == "group" and observe_participant(conn, ctx)
            if ciphertext is None:
                return None
            need_group = False
            if ctx.chat_type == "p2p":
                mapped = mapped_union_id(conn, ctx)
                if (
                    mapped is not None
                    and conn.execute(
                        "SELECT 1 FROM feishu_subjects WHERE subject_type='person' AND subject_id=%s",
                        (mapped,),
                    ).fetchone()
                ):
                    return None
            else:
                need_group = (
                    conn.execute(
                        "SELECT 1 FROM feishu_subjects WHERE subject_type='group' AND subject_id=%s",
                        (ctx.chat_id,),
                    ).fetchone()
                    is None
                )
                if not need_group and not refresh:
                    return None
        # Release the connection before making outbound HTTP requests.
        secret = open_app_secret(sv.settings, ctx.app_id, ciphertext)
        contact = FeishuContactClient(ctx.app_id, secret)
        identity = contact.lookup(ctx.sender_open_id) if ctx.chat_type == "p2p" else None
        group_identity = contact.lookup_group(ctx.chat_id) if need_group else None
        if refresh:
            try:
                identity = contact.lookup(ctx.sender_open_id)
            except ApiError:
                # An unavailable profile must not change group authorization.
                identity = None
        with sv.management.connection() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(740617092)")
            token = require_agent_scope(lookup_agent_token(conn, authorization), app_id=ctx.app_id)
            if capability is not None:
                check_app(conn, sv.settings, ctx, capability)
            current = conn.execute(
                "SELECT app_secret_ciphertext FROM gateway_apps WHERE app_id=%s",
                (ctx.app_id,),
            ).fetchone()
            if (current["app_secret_ciphertext"] if current else None) != ciphertext:
                raise ApiError(
                    503, "feishu_credentials_changed", "Retry after the credential update"
                )
            if ctx.chat_type == "p2p":
                assert identity is not None
                register_mapping(conn, ctx, identity, request_id=rid, token_id=token["id"])
            else:
                if group_identity is not None:
                    register_group(conn, ctx, group_identity, request_id=rid, token_id=token["id"])
                if refresh:
                    conn.execute(
                        """
                        UPDATE feishu_group_participants SET checked_at=now(),
                          name=coalesce(%s,name),union_id=coalesce(%s,union_id)
                        WHERE app_id=%s AND chat_id=%s AND open_id=%s
                    """,
                        (
                            identity.name if identity else None,
                            identity.union_id if identity else None,
                            ctx.app_id,
                            ctx.chat_id,
                            ctx.sender_open_id,
                        ),
                    )
    except ApiError as exc:
        return exc
    return None


def record_authorized_objects(
    conn: Conn,
    rid: str,
    token_id: str | None,
    *,
    object_count: int = 0,
    error_code: str | None = None,
    union_id: str | None = None,
    ctx: FeishuContext | None = None,
    source: str | None = None,
) -> None:
    details: dict[str, Any] = (
        {"reason": error_code} if error_code else {"object_count": object_count}
    )
    details["tool"] = "list_tables"
    if ctx is not None:
        kind, sid = ctx.subject()
        details.update(
            app_id=ctx.app_id,
            subject_type=kind,
            subject_id=sid,
            chat_type=ctx.chat_type,
            message_id=ctx.message_id,
            source_id=source,
        )
    if union_id is not None:
        details["union_id"] = union_id
        if ctx is not None and ctx.chat_type == "p2p":
            details["subject_id"] = union_id
    record(
        conn,
        request_id=rid,
        actor=f"agent:{token_id}" if token_id else "unknown",
        action="sql_authorized_objects.denied" if error_code else "sql_authorized_objects.listed",
        resource=rid,
        details=details,
    )


def audit_authorized_objects_denial(sv: Services, rid: str, code: str) -> None:
    with sv.management.connection() as conn:
        record_authorized_objects(conn, rid, None, error_code=code)


def list_authorized_objects(
    sv: Services, rid: str, authorization: list[str], payload: AuthorizedObjectsQuery
) -> AuthorizedObjectsResult:
    ctx = payload.feishu_context
    mapping_error = sync_feishu_subject(sv, rid, authorization, ctx, "list_tables")
    error: ApiError | None = None
    items: list[ApprovedObject] = []
    subject: GrantSubject | None = None
    with sv.management.connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        token = lookup_agent_token(conn, authorization)
        trusted_context = None
        try:
            require_agent_scope(token, app_id=ctx.app_id)
            trusted_context = ctx
            check_app(conn, sv.settings, ctx, "list_tables")
            if mapping_error:
                raise mapping_error
            subject = grant_subject(conn, ctx)
            items = [ApprovedObject.model_validate(row) for row in effective_objects(conn, subject)]
        except ApiError as exc:
            error = exc
        record_authorized_objects(
            conn,
            rid,
            token["id"] if token else None,
            object_count=len(items),
            error_code=error.code if error else None,
            union_id=subject.union_id if subject else None,
            ctx=trusted_context,
            source=sv.settings.source_id,
        )
    if error:
        raise error
    return AuthorizedObjectsResult(request_id=rid, items=items)


def admit(sv: Services, rid: str, authorization: list[str], payload: ExecutionCreate) -> Admission:
    token: dict[str, Any] | None = None
    tenant_key = sv.settings.feishu_tenant_key
    trusted_context: FeishuContext | None = None
    subject: GrantSubject | None = None
    shape: str | None = None
    source: str | None = None
    grants: list[str] = []
    metadata_views: frozenset[str] = frozenset()
    scope: list[dict[str, str]] | None = None
    error: ApiError | None = None
    statement: str | None = None
    mapping_error = sync_feishu_subject(sv, rid, authorization, payload.feishu_context, "query_sql")
    with sv.management.connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        token = lookup_agent_token(conn, authorization)
        try:
            ctx = payload.feishu_context
            require_agent_scope(token, app_id=ctx.app_id)
            trusted_context = ctx
            source = sv.settings.source_id
            check_app(conn, sv.settings, ctx, "query_sql")
            if mapping_error:
                raise mapping_error
            try:
                prepared = prepare_sql(payload.sql, len(payload.parameters))
                if len(prepared.references) > 64:
                    raise SqlPolicyError("Too many referenced objects")
                shape = fingerprint(payload.sql)
                statement = prepared.statement
                metadata_views = prepared.metadata_views
            except (SqlPolicyError, ValueError, UnicodeError, RecursionError):
                raise ApiError(
                    422, "unsupported_sql", "SQL is outside the supported read-only subset"
                ) from None
            if metadata_views:
                check_app(conn, sv.settings, ctx, "metadata_read")
            subject = grant_subject(conn, ctx)
            grants = resolve_grants(conn, subject, prepared.references)
            if metadata_views:
                scope = metadata_scope(conn, subject)
        except ApiError as exc:
            error = exc
        write_admission(
            conn,
            rid,
            token,
            trusted_context,
            tenant_key,
            source,
            shape,
            grants,
            metadata_views,
            error,
            subject,
        )
        if source is not None:
            ciphertext = sv.settings.sql_original_cipher.encrypt((rid + payload.sql).encode())
            conn.execute(
                "INSERT INTO sql_request_originals (request_id,ciphertext) VALUES (%s,%s)",
                (rid, ciphertext),
            )
    # The connection context above committed the decision and audit.
    if error:
        raise error
    assert token is not None and statement is not None
    return Admission(token["id"], statement, scope)


def finish(
    sv: Services,
    rid: str,
    admission: Admission,
    status: str,
    code: str | None,
    result: ExecutionResult | None,
    elapsed: int,
) -> None:
    row_count = result.row_count if result else None
    column_count = len(result.columns) if result else None
    truncated = result.truncated if result else None
    with sv.management.connection() as conn:
        conn.execute(
            "UPDATE sql_requests SET status=%s,error_code=%s,row_count=%s,column_count=%s,"
            "truncated=%s,elapsed_ms=%s,finished_at=now() WHERE request_id=%s AND status='executing'",
            (status, code, row_count, column_count, truncated, elapsed, rid),
        )
        record(
            conn,
            request_id=rid,
            actor=admission.actor,
            action=f"sql.{status}",
            resource=rid,
            details={"reason": code, "row_count": row_count, "elapsed_ms": elapsed},
        )


def json_cell(value: Any, depth: int = 0) -> Any:
    if depth > 32:
        raise ApiError(422, "unsupported_result", "Database value exceeds the serialization depth")
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, (datetime, date, sql_time)):
        return value.isoformat()
    if isinstance(value, (Decimal, UUID, timedelta)):
        return str(value)
    if isinstance(value, (bytes, memoryview)):
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, (tuple, list)):
        return [json_cell(element, depth + 1) for element in value]
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: json_cell(element, depth + 1) for key, element in value.items()}
    raise ApiError(422, "unsupported_result", "Database value has an unsupported result type")


def json_size(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


class BoundQuery(Protocol):
    @property
    def parameters(self) -> list[Any]: ...


async def read_business(
    sv: Services, rid: str, admission: Admission, payload: BoundQuery
) -> ExecutionResult:
    settings = sv.settings
    async with asyncio.timeout(settings.execution_timeout_ms / 1000):
        async with sv.execution.connection() as conn, conn.transaction():
            await conn.execute("SET TRANSACTION READ ONLY")
            async with AsyncRawServerCursor(conn, f"gw_{uuid4().hex}") as cursor:
                parameters: list[Any] = list(payload.parameters)
                if admission.metadata_scope is not None:
                    parameters.append(Jsonb(admission.metadata_scope))
                await cursor.execute(admission.statement, parameters or None)
                columns = [column.name for column in cursor.description or ()]
                base = ExecutionResult(
                    request_id=rid, columns=columns, rows=[], row_count=0, truncated=False
                )
                used = json_size(base.model_dump()) + 12  # room for row-count digits and flags
                if used > settings.max_result_bytes:
                    raise ApiError(
                        422, "result_columns_too_large", "Result columns exceed the response limit"
                    )
                for _ in range(settings.max_rows + 1):
                    row = await cursor.fetchone()
                    if row is None:
                        break
                    if len(base.rows) >= settings.max_rows:
                        base.truncated = True
                        break
                    encoded = [json_cell(cell) for cell in row]
                    used += json_size(encoded) + 1
                    if used > settings.max_result_bytes:
                        base.truncated = True
                        break
                    base.rows.append(encoded)
                base.row_count = len(base.rows)
                return base


async def wait_for_disconnect(request: Request) -> None:
    while not await request.is_disconnected():
        await asyncio.sleep(0.08)


async def with_disconnect(request: Request, work: Awaitable[ExecutionResult]) -> ExecutionResult:
    worker = asyncio.ensure_future(work)
    watcher = asyncio.create_task(wait_for_disconnect(request))
    try:
        done, _ = await asyncio.wait((worker, watcher), return_when=asyncio.FIRST_COMPLETED)
        if worker in done:
            return await worker
        raise ApiError(499, "request_cancelled", "Request disconnected")
    finally:
        watcher.cancel()
        worker.cancel()
        await asyncio.gather(watcher, worker, return_exceptions=True)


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


async def run_admitted(
    sv: Services,
    rid: str,
    admission: Admission,
    payload: BoundQuery,
    request: Request,
    started: float,
    complete: Callable[
        [Services, str, Admission, str, str | None, ExecutionResult | None, int], None
    ],
) -> ExecutionResult:
    status = "failed"
    error: ApiError | None = None
    result: ExecutionResult | None = None
    try:
        if sv.execution_slots.locked():
            raise ApiError(429, "execution_busy", "Execution capacity reached")
        async with sv.execution_slots:
            result = await with_disconnect(request, read_business(sv, rid, admission, payload))
            status = "succeeded"
    except ApiError as exc:
        status = "cancelled" if exc.status == 499 else "failed"
        error = exc
    except (TimeoutError, QueryCanceled):
        status = "timed_out"
        error = ApiError(504, "execution_timed_out", "The business query timed out")
    except (psycopg.OperationalError, PoolTimeout, TooManyRequests) as exc:
        log.warning(
            "business query unavailable request_id=%s error_type=%s detail=%s",
            rid,
            type(exc).__name__,
            str(exc),
            exc_info=True,
        )
        error = ApiError(503, "execution_unavailable", "The business database is unavailable")
    except (psycopg.Error, ValueError, UnicodeError, OverflowError):
        error = ApiError(422, "query_failed", "The business database could not run this query")
    except asyncio.CancelledError:
        try:
            await asyncio.wait_for(
                run_in_threadpool(
                    complete,
                    sv,
                    rid,
                    admission,
                    "cancelled",
                    "request_cancelled",
                    None,
                    int((time.monotonic() - started) * 1000),
                ),
                timeout=6,
            )
        except (asyncio.CancelledError, TimeoutError, psycopg.Error, PoolTimeout, TooManyRequests):
            log.error("cancelled execution outcome requires reconciliation request_id=%s", rid)
        raise
    try:
        await run_in_threadpool(
            complete,
            sv,
            rid,
            admission,
            status,
            error.code if error else None,
            result,
            int((time.monotonic() - started) * 1000),
        )
    except (psycopg.Error, PoolTimeout, TooManyRequests) as exc:
        log.error(
            "execution outcome requires reconciliation request_id=%s error_type=%s detail=%s",
            rid,
            type(exc).__name__,
            str(exc),
            exc_info=True,
        )
        raise ApiError(
            503, "execution_outcome_pending", "Execution outcome requires reconciliation"
        ) from None
    if error:
        raise error
    assert result is not None
    return result
