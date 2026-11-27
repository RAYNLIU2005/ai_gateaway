from __future__ import annotations

from fastapi import APIRouter, Request, Response

from .. import schemas as s
from .common import (
    ID,
    PERMISSION_ACTIONS,
    RECORD_READ_ROLES,
    Editor,
    EventID,
    Limit,
    Offset,
    User,
    event,
    fetch_one,
    list_page,
    mutation,
    require,
    services,
)

router = APIRouter()


@router.get("/objects", response_model=s.Page[s.ApprovedObject])
def objects(request: Request, _admin: User, limit: Limit = 25, offset: Offset = 0):
    return list_page(request, "approved_objects", limit, offset)


@router.get("/permissions", response_model=s.Page[s.Grant])
def grants(request: Request, admin: User, limit: Limit = 25, offset: Offset = 0):
    require(admin, *RECORD_READ_ROLES)
    return list_page(request, "object_grants", limit, offset)


@router.get("/permission-changes", response_model=s.Page[s.AuditSummary])
def permission_changes(request: Request, admin: User, limit: Limit = 25, offset: Offset = 0):
    require(admin, *RECORD_READ_ROLES)
    return list_page(request, "audit_events", limit, offset, permission_changes=True)


@router.get("/permission-changes/{event_id}", response_model=s.AuditEvent)
def get_permission_change(event_id: EventID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with services(request).management.connection() as conn:
        return fetch_one(
            conn, f"SELECT * FROM audit_events WHERE id=%s AND {PERMISSION_ACTIONS}", (event_id,)
        )


@router.delete("/object-grants/{entry_id}", status_code=204)
def revoke_grant(entry_id: ID, request: Request, admin: Editor) -> Response:
    require(admin, "owner", "operator")
    with mutation(request, admin) as conn:
        row = fetch_one(conn, "SELECT * FROM object_grants WHERE id=%s", (entry_id,))
        if row["revoked_at"] is None:
            conn.execute("UPDATE object_grants SET revoked_at=now() WHERE id=%s", (entry_id,))
            event(conn, request, admin, "grant.revoked", entry_id, approval_id=row["approval_id"])
    return Response(status_code=204)
