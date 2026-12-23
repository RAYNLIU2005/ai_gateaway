"""Owner-managed Feishu application registry."""

from datetime import UTC, datetime

from fastapi import APIRouter, Request
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from .. import schemas as s
from ..errors import ApiError
from .common import (
    Editor,
    Limit,
    Offset,
    User,
    event,
    found,
    list_page,
    mutation,
    require,
    services,
)
from .models import ExecutionToken, GatewayApp, ObjectGrant, SqlRequest

router = APIRouter(prefix="/gateway-apps")


@router.get("", response_model=s.Page[s.GatewayAppRecord])
def apps(request: Request, _admin: User, limit: Limit = 25, offset: Offset = 0):
    active_tokens = (
        select(func.count())
        .where(
            ExecutionToken.app_id == GatewayApp.app_id,
            ExecutionToken.revoked_at.is_(None),
            ExecutionToken.expires_at > func.statement_timestamp(),
        )
        .correlate(GatewayApp)
        .scalar_subquery()
    )
    grants = ObjectGrant.__table__
    active = (grants.c.app_id == GatewayApp.app_id, grants.c.revoked_at.is_(None))
    subject_count = (
        select(func.count(distinct(func.row(grants.c.subject_type, grants.c.subject_id))))
        .where(*active)
        .correlate(GatewayApp)
        .scalar_subquery()
    )
    grant_count = select(func.count()).where(*active).correlate(GatewayApp).scalar_subquery()
    last_call = (
        select(func.max(SqlRequest.created_at))
        .where(SqlRequest.app_id == GatewayApp.app_id)
        .correlate(GatewayApp)
        .scalar_subquery()
    )
    return list_page(
        request,
        select(
            GatewayApp.__table__,
            active_tokens.label("active_tokens"),
            subject_count.label("subject_count"),
            grant_count.label("object_grant_count"),
            last_call.label("last_call_at"),
        ).order_by(GatewayApp.display_name, GatewayApp.app_id),
        limit,
        offset,
    )


def record_app(
    session: Session, request: Request, admin: Editor, row: GatewayApp, action: str
) -> s.GatewayAppRecord:
    event(
        session,
        request,
        admin,
        action,
        row.app_id,
        status=row.status,
        capabilities=row.enabled_capabilities,
    )
    session.refresh(row)
    return s.GatewayAppRecord.model_validate(row, from_attributes=True)


@router.post("", status_code=201, response_model=s.GatewayAppRecord)
def create_app(payload: s.GatewayAppCreate, request: Request, admin: Editor):
    require(admin, "owner")
    settings = services(request).settings
    with mutation(request, admin) as session:
        if session.get(GatewayApp, payload.app_id) is not None:
            raise ApiError(409, "app_exists", "Feishu application is already registered")
        row = GatewayApp(
            **payload.model_dump(),
            tenant_key=settings.feishu_tenant_key,
            source_id=settings.source_id,
            status="pending",
            enabled_capabilities=[],
            created_by=admin.id,
            updated_by=admin.id,
        )
        session.add(row)
        return record_app(session, request, admin, row, "app.registered")


@router.patch("/{app_id}", response_model=s.GatewayAppRecord)
def update_app(app_id: s.Identifier, payload: s.GatewayAppUpdate, request: Request, admin: Editor):
    require(admin, "owner")
    if payload.status == "enabled" and not payload.enabled_capabilities:
        raise ApiError(422, "app_capability_required", "Select at least one query capability")
    with mutation(request, admin) as session:
        row = found(session.get(GatewayApp, app_id))
        if row.status == "revoked":
            raise ApiError(409, "app_revoked", "Revoked applications cannot be modified")
        row.display_name = payload.display_name
        row.status = payload.status
        row.enabled_capabilities = sorted(payload.enabled_capabilities)
        row.updated_by = admin.id
        row.updated_at = datetime.now(UTC)
        return record_app(session, request, admin, row, "app.updated")
