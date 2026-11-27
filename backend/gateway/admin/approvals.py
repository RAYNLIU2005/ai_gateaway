from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import select

from .. import schemas as s
from . import approval_service
from .common import (
    ID,
    RECORD_READ_ROLES,
    Editor,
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
from .models import Approval

router = APIRouter()


@router.get("/approvals", response_model=s.Page[s.ApprovalSummary])
def approvals(request: Request, admin: User, limit: Limit = 25, offset: Offset = 0):
    require(admin, *RECORD_READ_ROLES)
    query = select(
        Approval.id,
        Approval.subject_type,
        Approval.app_id,
        Approval.tenant_key,
        Approval.subject_id,
        Approval.status,
        Approval.requested_by,
        Approval.oa_status,
        Approval.created_at,
        Approval.decided_at,
    ).order_by(Approval.created_at.desc(), Approval.id.desc())
    return list_page(request, query, limit, offset)


@router.get("/approvals/{entry_id}", response_model=s.Approval)
def get_approval(entry_id: ID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with management_session(request) as session:
        return found(session.get(Approval, entry_id))


@router.post("/approvals", status_code=201, response_model=s.Approval)
def request_approval(payload: s.ApprovalCreate, request: Request, admin: Editor):
    require(admin, "owner", "operator")
    with mutation(request, admin) as session:
        row = approval_service.submit(session, payload, admin.id)
        event(
            session, request, admin, "approval.requested", row.id, subject_type=payload.subject_type
        )
    return row


@router.post("/approvals/{entry_id}/decisions", status_code=201, response_model=s.Approval)
def decide_approval(entry_id: ID, payload: s.DecisionCreate, request: Request, admin: Editor):
    require(admin, "owner", "approver")
    with mutation(request, admin) as session:
        row, grant_ids = approval_service.decide(session, entry_id, payload, admin.id)
        event(
            session, request, admin, f"approval.{payload.decision}", entry_id, grant_ids=grant_ids
        )
    return row
