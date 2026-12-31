from __future__ import annotations

from typing import Any

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Query, Request
from sqlalchemy import Select, case, func, or_, select, text

from .. import schemas as s
from ..errors import ApiError, found
from ..models import Administrator, AuditEvent, ExecutionToken, GatewayApp, SqlRequest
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
    error_code: str | None = Query(default=None, min_length=1, max_length=128),
):
    require(admin, *RECORD_READ_ROLES)
    query = (
        select(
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
        .outerjoin(GatewayApp, GatewayApp.app_id == SqlRequest.app_id)
        .order_by(SqlRequest.created_at.desc(), SqlRequest.request_id.desc())
    )
    if request_id is not None:
        query = query.where(SqlRequest.request_id == request_id)
    if app_id is not None:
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
    values = {column.key: getattr(row, column.key) for column in SqlRequest.__table__.columns}
    values["app_name"] = app_name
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
