from __future__ import annotations

from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb

from gateway.audit import record
from gateway.db import Services
from gateway.errors import ApiError
from gateway.feishu.contacts import sender_snapshot
from gateway.modules.authorization.contracts import GrantSubject
from gateway.modules.execution.contracts import Admission, ExecutionOutcome
from gateway.schemas import (
    FeishuContext,
)

POLICY_VERSION = "postgres17-mvp-5"
Conn = Connection[dict[str, Any]]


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


def finish(
    sv: Services,
    rid: str,
    admission: Admission,
    outcome: ExecutionOutcome,
) -> None:
    status, code, elapsed = outcome.status, outcome.code, outcome.elapsed_ms
    with sv.management.connection() as conn:
        conn.execute(
            "UPDATE sql_requests SET status=%s,error_code=%s,row_count=%s,column_count=%s,"
            "truncated=%s,elapsed_ms=%s,finished_at=now() WHERE request_id=%s AND status='executing'",
            (
                status,
                code,
                outcome.row_count,
                outcome.column_count,
                outcome.truncated,
                elapsed,
                rid,
            ),
        )
        record(
            conn,
            request_id=rid,
            actor=admission.actor,
            action=f"sql.{status}",
            resource=rid,
            details={"reason": code, "row_count": outcome.row_count, "elapsed_ms": elapsed},
        )
