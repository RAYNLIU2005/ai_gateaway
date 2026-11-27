from __future__ import annotations

from fastapi import APIRouter, Request, Response
from sqlalchemy import func, select, update

from .. import schemas as s
from .common import (
    ID,
    RECORD_READ_ROLES,
    Editor,
    EventID,
    Limit,
    Offset,
    User,
    event,
    found,
    list_page,
    management_session,
    mutation,
    require,
)
from .models import ApprovedObject, AuditEvent, ObjectGrant
from .records import audit_summary_query

PERMISSION_ACTIONS = ("approval.approved", "grant.revoked")

router = APIRouter()


@router.get("/objects", response_model=s.Page[s.ApprovedObject])
def objects(request: Request, _admin: User, limit: Limit = 25, offset: Offset = 0):
    query = select(ApprovedObject.__table__).order_by(
        ApprovedObject.schema, ApprovedObject.object_name
    )
    return list_page(request, query, limit, offset)


@router.get("/permissions", response_model=s.Page[s.Grant])
def grants(request: Request, admin: User, limit: Limit = 25, offset: Offset = 0):
    require(admin, *RECORD_READ_ROLES)
    query = select(ObjectGrant.__table__).order_by(
        ObjectGrant.created_at.desc(), ObjectGrant.id.desc()
    )
    return list_page(request, query, limit, offset)


@router.get("/permission-changes", response_model=s.Page[s.AuditSummary])
def permission_changes(request: Request, admin: User, limit: Limit = 25, offset: Offset = 0):
    require(admin, *RECORD_READ_ROLES)
    query = audit_summary_query().where(AuditEvent.action.in_(PERMISSION_ACTIONS))
    return list_page(request, query, limit, offset)


@router.get("/permission-changes/{event_id}", response_model=s.AuditEvent)
def get_permission_change(event_id: EventID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with management_session(request) as session:
        return found(
            session.scalar(
                select(AuditEvent).where(
                    AuditEvent.id == event_id,
                    AuditEvent.action.in_(PERMISSION_ACTIONS),
                )
            )
        )


@router.delete("/object-grants/{entry_id}", status_code=204)
def revoke_grant(entry_id: ID, request: Request, admin: Editor) -> Response:
    require(admin, "owner", "operator")
    with mutation(request, admin) as session:
        row = found(session.get(ObjectGrant, entry_id))
        if row.revoked_at is None:
            session.execute(
                update(ObjectGrant).where(ObjectGrant.id == entry_id).values(revoked_at=func.now())
            )
            event(session, request, admin, "grant.revoked", entry_id, approval_id=row.approval_id)
    return Response(status_code=204)
