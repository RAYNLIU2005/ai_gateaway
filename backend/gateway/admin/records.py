from __future__ import annotations

from fastapi import APIRouter, Request

from .. import schemas as s
from .common import (
    ID,
    RECORD_READ_ROLES,
    EventID,
    Limit,
    Offset,
    RequestFilter,
    User,
    fetch_one,
    list_page,
    require,
    services,
)

router = APIRouter()


@router.get("/sql-requests", response_model=s.Page[s.SqlSummary])
def sql_requests(
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    request_id: RequestFilter = None,
):
    require(admin, *RECORD_READ_ROLES)
    return list_page(request, "sql_requests", limit, offset, request_id)


@router.get("/sql-requests/{entry_id}", response_model=s.SqlRecord)
def get_sql_request(entry_id: ID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with services(request).management.connection() as conn:
        return fetch_one(conn, "SELECT * FROM sql_requests WHERE request_id=%s", (entry_id,))


@router.get("/audit-events", response_model=s.Page[s.AuditSummary])
def audit_events(
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    request_id: RequestFilter = None,
):
    require(admin, *RECORD_READ_ROLES)
    return list_page(request, "audit_events", limit, offset, request_id)


@router.get("/audit-events/{event_id}", response_model=s.AuditEvent)
def get_audit_event(event_id: EventID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with services(request).management.connection() as conn:
        return fetch_one(conn, "SELECT * FROM audit_events WHERE id=%s", (event_id,))
