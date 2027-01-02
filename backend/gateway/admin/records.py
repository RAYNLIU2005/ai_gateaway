from __future__ import annotations

from typing import Any, Literal

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Query, Request
from pydantic import AwareDatetime
from sqlalchemy import Select, case, func, or_, select, text

from gateway.modules.applications.infrastructure.orm import ExecutionToken, GatewayApp
from gateway.modules.audit.infrastructure.orm import AuditEvent
from gateway.modules.authorization.infrastructure.orm import ObjectGrant
from gateway.modules.execution.infrastructure.orm import SqlRequest
from gateway.modules.identity.infrastructure.orm import Administrator, FeishuSubject

from .. import schemas as s
from ..errors import ApiError, found
from .common import (
    ID,
    RECORD_READ_ROLES,
    EventID,
    Limit,
    Offset,
    RequestFilter,
    User,
    event,
    list_page,
    management_session,
    mutation,
    require,
    services,
)

router = APIRouter()


def audit_summary_query():
    actor = AuditEvent.actor
    admin_prefix = "administrator:"
    agent_prefix = "agent:"
    # Successful logins and logouts were stored with a bare administrator ID.
    legacy_admin = AuditEvent.action.in_(("admin.login", "admin.logout")) & actor.regexp_match(
        r"^[0-9a-f]{32}$"
    )
    is_admin = actor.startswith(admin_prefix) | legacy_admin
    is_agent = actor.startswith(agent_prefix)
    admin_key = case(
        (actor.startswith(admin_prefix), func.substr(actor, len(admin_prefix) + 1)),
        (legacy_admin, actor),
    )
    token_key = case((is_agent, func.substr(actor, len(agent_prefix) + 1)))
    return (
        select(
            AuditEvent.id,
            AuditEvent.request_id,
            actor,
            AuditEvent.action,
            AuditEvent.resource,
            AuditEvent.created_at,
            case(
                (is_admin, "administrator"),
                (is_agent, "agent"),
                (actor.startswith("system:") | (actor == "system"), "system"),
                (actor == "deployment", "deployment"),
                (actor == "anonymous", "anonymous"),
                else_="unknown",
            ).label("actor_type"),
            func.coalesce(Administrator.username, ExecutionToken.name).label("actor_name"),
            func.coalesce(Administrator.id, ExecutionToken.id).label("actor_id"),
        )
        .outerjoin(Administrator, Administrator.id == admin_key)
        .outerjoin(ExecutionToken, ExecutionToken.id == token_key)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
    )


def audit_detail(request: Request, query: Select[Any]):
    with management_session(request) as session:
        return found(
            session.execute(query.add_columns(AuditEvent.details)).mappings().one_or_none()
        )


@router.get("/sql-requests", response_model=s.Page[s.SqlSummary])
def sql_requests(
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    request_id: RequestFilter = None,
    app_id: str | None = Query(default=None, min_length=1, max_length=128),
    chat_type: s.ChatType | None = None,
    started_at: AwareDatetime | None = None,
    ended_at: AwareDatetime | None = None,
    status: Literal[
        "succeeded",
        "failed",
        "denied",
        "executing",
        "timed_out",
        "cancelled",
        "exception",
        "execution_error",
        "admitted",
    ]
    | None = None,
    subject_key: str | None = Query(None, min_length=1, max_length=256),
    sender_key: str | None = Query(None, min_length=1, max_length=256),
    object_ref: str | None = Query(None, min_length=1, max_length=256),
    category: str | None = Query(None, min_length=1, max_length=128),
    exact_app: bool = False,
    error_code: str | None = Query(default=None, min_length=1, max_length=128),
):
    require(admin, *RECORD_READ_ROLES)
    if started_at and ended_at and started_at >= ended_at:
        raise ApiError(422, "invalid_time_range", "Start must precede end")
    subject_type = case(
        (SqlRequest.chat_type == "group", "group"), (SqlRequest.chat_type == "p2p", "person")
    )
    subject_key_expr = case(
        (SqlRequest.chat_type == "group", SqlRequest.chat_id),
        (SqlRequest.chat_type == "p2p", SqlRequest.sender_union_id),
    )
    query = (
        select(
            subject_key_expr.label("subject_key"),
            FeishuSubject.name.label("subject_name"),
            SqlRequest.request_id,
            SqlRequest.agent_name,
            SqlRequest.sender_name,
            SqlRequest.app_id,
            GatewayApp.display_name.label("app_name"),
            SqlRequest.chat_type,
            SqlRequest.status,
            SqlRequest.error_code,
            SqlRequest.row_count,
            SqlRequest.elapsed_ms,
            SqlRequest.created_at,
            SqlRequest.updated_at,
        )
        .outerjoin(
            FeishuSubject,
            (FeishuSubject.subject_type == subject_type)
            & (FeishuSubject.subject_id == subject_key_expr),
        )
        .outerjoin(GatewayApp, GatewayApp.app_id == SqlRequest.app_id)
        .order_by(SqlRequest.created_at.desc(), SqlRequest.request_id.desc())
    )
    if request_id is not None:
        query = query.where(SqlRequest.request_id == request_id)
    if started_at:
        query = query.where(SqlRequest.created_at >= started_at)
    if ended_at:
        query = query.where(SqlRequest.created_at < ended_at)
    if status == "exception":
        query = query.where(SqlRequest.status.in_(("denied", "timed_out", "failed", "cancelled")))
    elif status == "execution_error":
        query = query.where(SqlRequest.status.in_(("timed_out", "failed", "cancelled")))
    elif status == "admitted":
        query = query.where(SqlRequest.status != "denied")
    elif status:
        query = query.where(SqlRequest.status == status)
    if subject_key:
        query = query.where(subject_key_expr == subject_key, SqlRequest.token_id.is_not(None))
    if sender_key:
        query = query.where(
            SqlRequest.sender_union_id == sender_key, SqlRequest.token_id.is_not(None)
        )
    if category:
        query = query.where(
            func.coalesce(func.nullif(GatewayApp.category, ""), "未分类") == category
        )
    if object_ref:
        query = query.where(
            select(ObjectGrant.id)
            .where(
                ObjectGrant.schema + "." + ObjectGrant.object_name == object_ref,
                SqlRequest.grant_ids.op("?")(ObjectGrant.id),
            )
            .exists()
        )
    if app_id and exact_app:
        query = query.where(SqlRequest.app_id == app_id)
    elif app_id is not None:
        query = query.where(or_(SqlRequest.app_id == app_id, GatewayApp.display_name == app_id))
    if chat_type is not None:
        query = query.where(SqlRequest.chat_type == chat_type)
    if error_code is not None:
        query = query.where(SqlRequest.error_code == error_code)
    return list_page(request, query, limit, offset)


@router.get("/sql-requests/{entry_id}", response_model=s.SqlRecord)
def get_sql_request(entry_id: ID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with management_session(request) as session:
        row = found(session.get(SqlRequest, entry_id))
        app_name = session.scalar(
            select(GatewayApp.display_name).where(GatewayApp.app_id == row.app_id)
        )
        refs = session.scalars(
            select(ObjectGrant.schema + "." + ObjectGrant.object_name).where(
                ObjectGrant.id.in_(row.grant_ids)
            )
        ).all()
        key = row.chat_id if row.chat_type == "group" else row.sender_union_id
        source = "snapshot" if key else "unknown"
        if not key and row.chat_type == "p2p" and row.token_id:
            # Only a unique verified union ID recorded by this exact execution.
            keys = session.scalars(
                select(AuditEvent.details["union_id"].astext)
                .where(
                    AuditEvent.request_id == entry_id,
                    AuditEvent.resource == entry_id,
                    AuditEvent.action.in_(("sql.admitted", "sql.denied")),
                    AuditEvent.actor == "agent:" + row.token_id,
                    AuditEvent.details["union_id"].astext.is_not(None),
                )
                .distinct()
            ).all()
            if len(keys) == 1 and keys[0]:
                key = keys[0]
                source = "audit"
        subject = (
            session.get(FeishuSubject, ("group" if row.chat_type == "group" else "person", key))
            if key
            else None
        )
    values = {column.key: getattr(row, column.key) for column in SqlRequest.__table__.columns}
    values.update(
        app_name=app_name,
        subject_key=key,
        subject_name=subject.name if subject else None,
        referenced_objects=sorted(set(refs)),
        identity_source=source,
    )
    return s.SqlRecord.model_validate(values)


@router.get("/sql-requests/{entry_id}/sql", response_model=s.SqlOriginal)
def get_sql_original(entry_id: ID, request: Request, admin: User) -> s.SqlOriginal:
    require(admin, "owner")
    with mutation(request, admin) as session:
        ciphertext = session.scalar(
            text(
                "SELECT ciphertext FROM sql_request_originals "
                "WHERE request_id=:rid AND expires_at > statement_timestamp()"
            ),
            {"rid": entry_id},
        )
        if ciphertext is None:
            raise ApiError(404, "sql_original_unavailable", "The SQL original is not available")
        try:
            original = services(request).settings.sql_original_cipher.decrypt(ciphertext).decode()
            if not original.startswith(entry_id):
                raise InvalidToken
        except (InvalidToken, UnicodeError):
            raise ApiError(
                503, "sql_original_unreadable", "The SQL original could not be read"
            ) from None
        event(
            session,
            request,
            admin,
            "sql.original_read",
            entry_id,
            related_request_id=entry_id,
            read_request_id=request.state.request_id,
        )
    return s.SqlOriginal(sql=original[len(entry_id) :])


@router.get("/audit-events", response_model=s.Page[s.AuditSummary])
def audit_events(
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    request_id: RequestFilter = None,
    exclude_sql_execution: bool = False,
):
    require(admin, *RECORD_READ_ROLES)
    query = audit_summary_query()
    if exclude_sql_execution:
        query = query.where(
            ~AuditEvent.action.startswith("sql.") | (AuditEvent.action == "sql.original_read")
        )
    if request_id is not None:
        query = query.where(AuditEvent.request_id == request_id)
    return list_page(request, query, limit, offset)


@router.get("/audit-events/{event_id}", response_model=s.AuditEvent)
def get_audit_event(event_id: EventID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    return audit_detail(request, audit_summary_query().where(AuditEvent.id == event_id))
