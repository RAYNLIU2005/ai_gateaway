from __future__ import annotations

from fastapi import APIRouter, Query, Request
from sqlalchemy import or_, select, text

from gateway.modules.approvals.infrastructure.orm import Approval
from gateway.modules.identity.infrastructure.orm import FeishuSubject

from .. import schemas as s
from ..approvals import service as approval_service
from ..errors import ApiError, found
from .common import (
    ID,
    RECORD_READ_ROLES,
    Editor,
    Limit,
    Offset,
    User,
    event,
    list_page,
    management_session,
    mutation,
    registered_admin_name,
    registered_subject_name,
    require,
    services,
)

router = APIRouter()


@router.get("/approvals", response_model=s.Page[s.ApprovalSummary])
def approvals(
    request: Request,
    admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    subject_id: str | None = Query(None, min_length=1, max_length=256),
    subject_type: s.SubjectType | None = None,
    pending: bool = False,
    view: s.ApprovalView | None = None,
):
    require(admin, *RECORD_READ_ROLES)
    query = select(
        Approval.id,
        Approval.subject_type,
        Approval.app_id,
        Approval.subject_id,
        registered_subject_name(Approval.subject_type, Approval.subject_id),
        Approval.status,
        Approval.requested_by,
        registered_admin_name(Approval.requested_by),
        Approval.oa_status,
        Approval.created_at,
        Approval.updated_at,
        Approval.decided_at,
    ).order_by(Approval.created_at.desc(), Approval.id.desc())
    if subject_id:
        query = query.where(Approval.subject_id == subject_id)
    if subject_type:
        query = query.where(Approval.subject_type == subject_type)
    if pending:
        query = query.where(Approval.status == "pending")
    if view:
        has_error = or_(Approval.oa_status == "blocked", Approval.oa_error.is_not(None))
        if view == "pending":
            query = query.where(Approval.status == "pending", has_error.is_not(True))
        elif view == "synced":
            query = query.where(Approval.status == "approved")
        elif view == "rejected":
            query = query.where(
                Approval.status.in_(("rejected", "canceled", "deleted")), has_error.is_not(True)
            )
        else:
            query = query.where(has_error)
    return list_page(request, query, limit, offset)


@router.get("/approvals/{entry_id}", response_model=s.Approval)
def get_approval(entry_id: ID, request: Request, admin: User):
    require(admin, *RECORD_READ_ROLES)
    with management_session(request) as session:
        query = select(
            Approval.__table__,
            registered_subject_name(Approval.subject_type, Approval.subject_id),
            registered_admin_name(Approval.requested_by),
        ).where(Approval.id == entry_id)
        return found(session.execute(query).mappings().one_or_none())


@router.post(
    "/approvals",
    status_code=201,
    response_model=s.Approval,
    description=(
        "Queue Feishu OA for a registered personal subject using its union_id and the "
        "configured app mapping. Does not grant permissions. Group approvals must be "
        "submitted by a trusted Agent."
    ),
    responses={
        403: {"model": s.ErrorResponse, "description": "Admin role or OA scope is not allowed"},
        404: {"model": s.ErrorResponse, "description": "Feishu subject not found"},
        422: {"model": s.ErrorResponse, "description": "Invalid applicant, subject, or objects"},
        503: {"model": s.ErrorResponse, "description": "Storage unavailable or OA not configured"},
    },
)
def request_approval(payload: s.ApprovalCreate, request: Request, admin: Editor):
    require(admin, "owner", "operator")
    settings = services(request).settings
    config = approval_service.require_oa_scope(settings.feishu_oa, payload.app_id)
    if payload.subject_type != "person":
        raise ApiError(422, "oa_group_requires_agent", "Group OA must be requested by an Agent")
    with mutation(request, admin) as session:
        subject = found(session.get(FeishuSubject, (payload.subject_type, payload.subject_id)))
        if subject.subject_type == "person":
            mapping = (
                session.execute(
                    text(
                        "SELECT open_id FROM feishu_user_mapping "
                        "WHERE union_id=:subject_id AND app_id=:app_id AND disabled_at IS NULL"
                    ),
                    {"subject_id": subject.subject_id, "app_id": payload.app_id},
                )
                .mappings()
                .first()
            )
            if mapping is None:
                if approval_service.OPEN_ID.fullmatch(subject.subject_id) is None:
                    raise ApiError(
                        422, "invalid_oa_applicant", "The personal subject has no app mapping"
                    )
                applicant = subject.subject_id
            else:
                applicant = mapping["open_id"]
        else:
            applicant = subject.subject_id
        row = approval_service.queue_oa(
            session,
            config,
            tenant_key=settings.feishu_tenant_key,
            subject=subject,
            refs=payload.objects,
            reason=payload.reason,
            applicant=applicant,
            requested_by=admin.id,
        )
        event(session, request, admin, "oa.requested", row.id, subject_type=payload.subject_type)
    return row


@router.post("/approvals/{entry_id}/decisions", status_code=201, response_model=s.Approval)
def decide_approval(entry_id: ID, payload: s.DecisionCreate, request: Request, admin: Editor):
    require(admin, "owner", "approver")
    with mutation(request, admin) as session:
        row, grant_ids = approval_service.decide(
            session, entry_id, payload, admin.id, services(request).settings.feishu_tenant_key
        )
        event(
            session, request, admin, f"approval.{payload.decision}", entry_id, grant_ids=grant_ids
        )
    return row
