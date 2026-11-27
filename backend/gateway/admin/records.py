from __future__ import annotations

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Request
from sqlalchemy import select, text

from .. import schemas as s
from ..errors import ApiError
from .common import (
    ID,
    RECORD_READ_ROLES,
    EventID,
    Limit,
    Offset,
    RequestFilter,
    User,
    event,
    found,
    list_page,
    management_session,
    mutation,
    require,
    services,
)
from .models import AuditEvent, SqlRequest

router = APIRouter()


def audit_summary_query():
    return select(
        AuditEvent.id,
        AuditEvent.request_id,
        AuditEvent.actor,
        AuditEvent.action,
        AuditEvent.resource,
        AuditEvent.created_at,
    ).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())


@router.get("/sql-requests", response_model=s.Page[s.SqlSummary])
def sql_requests(
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    request_id: RequestFilter = None,
):
    require(admin, *RECORD_READ_ROLES)
    query = select(
        SqlRequest.request_id,
        SqlRequest.agent_name,
        SqlRequest.chat_type,
        SqlRequest.status,
        SqlRequest.error_code,
        SqlRequest.row_count,
        SqlRequest.elapsed_ms,
        SqlRequest.created_at,
        SqlRequest.updated_at,
    ).order_by(SqlRequest.created_at.desc(), SqlRequest.request_id.desc())
    if request_id is not None:
        query = query.where(SqlRequest.request_id == request_id)
    return list_page(request, query, limit, offset)


@router.get("/sql-requests/{entry_id}", response_model=s.SqlRecord)
def get_sql_request(entry_id: ID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with management_session(request) as session:
        return found(session.get(SqlRequest, entry_id))


@router.get("/sql-requests/{entry_id}/sql", response_model=s.SqlOriginal)
def get_sql_original(entry_id: ID, request: Request, admin: User) -> s.SqlOriginal:
    require(admin, "owner")
    with mutation(request, admin) as session:
        ciphertext = session.scalar(
            text(
                "SELECT ciphertext FROM gateway.sql_request_originals "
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
    with management_session(request) as session:
        return found(session.get(AuditEvent, event_id))
