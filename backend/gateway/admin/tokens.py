from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import APIRouter, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from gateway.modules.applications.infrastructure.orm import ExecutionToken, GatewayApp
from gateway.modules.execution.infrastructure.orm import SqlRequest

from .. import schemas as s
from ..errors import ApiError, found
from .common import (
    ID,
    Editor,
    Limit,
    Offset,
    RecordFilter,
    User,
    event,
    list_page,
    mutation,
    require,
    services,
)

router = APIRouter()


@router.get("/execution-tokens", response_model=s.Page[s.Token], response_model_exclude_none=False)
def list_tokens(
    request: Request,
    _admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    record_id: RecordFilter = None,
    app_id: s.Identifier | None = None,
):
    return token_page(request, limit, offset, record_id, app_id)


def token_page(
    request: Request,
    limit: int,
    offset: int,
    record_id: str | None,
    app_id: str | None,
    *,
    include_usage: bool = False,
):
    query = (
        select(
            ExecutionToken.id,
            ExecutionToken.name,
            ExecutionToken.app_id,
            ExecutionToken.expires_at,
            ExecutionToken.revoked_at,
            ExecutionToken.created_at,
            ExecutionToken.updated_at,
            GatewayApp.status.label("app_status"),
        )
        .outerjoin(GatewayApp, GatewayApp.app_id == ExecutionToken.app_id)
        .where(ExecutionToken.deleted_at.is_(None))
        .order_by(ExecutionToken.created_at.desc(), ExecutionToken.id.desc())
    )
    if include_usage:
        latest = (
            select(func.max(SqlRequest.created_at))
            .where(
                SqlRequest.app_id == ExecutionToken.app_id,
                SqlRequest.token_id == ExecutionToken.id,
            )
            .correlate(ExecutionToken)
            .scalar_subquery()
        )
        query = query.add_columns(latest.label("last_call_at"))
    if record_id is not None:
        query = query.where(ExecutionToken.id == record_id)
    if app_id is not None:
        query = query.where(ExecutionToken.app_id == app_id)
    return list_page(request, query, limit, offset)


@router.post("/execution-tokens", status_code=201, response_model=s.IssuedToken)
def issue_token(payload: s.TokenCreate, request: Request, admin: Editor):
    require(admin, "owner")
    with mutation(request, admin) as session:
        app = session.get(GatewayApp, payload.app_id)
        if app is None and services(request).settings.app_registry_required:
            raise ApiError(
                409,
                "app_token_unavailable",
                "Register and activate the application before issuing a token",
            )
        return insert_token(session, request, admin, payload.app_id, payload, app)


def insert_token(
    session: Session,
    request: Request,
    admin: Editor,
    app_id: str,
    payload: s.TokenOptions,
    app: GatewayApp | None,
) -> s.IssuedToken:
    if app is not None and app.status in {"disabled", "revoked"}:
        raise ApiError(
            409, "app_token_unavailable", "Activate the application before issuing a token"
        )
    secret = "qgw_" + secrets.token_urlsafe(32)
    row = ExecutionToken(
        id=uuid4().hex,
        token_hash=hashlib.sha256(secret.encode()).hexdigest(),
        name=payload.name,
        app_id=app_id,
        created_by=admin.id,
        expires_at=datetime.now(UTC) + timedelta(days=payload.expires_in_days),
    )
    session.add(row)
    event(session, request, admin, "token.issued", row.id, app_id=app_id)
    result = s.Token.model_validate(row)
    return s.IssuedToken.model_validate(
        {
            **result.model_dump(),
            "token": secret,
            "app_status": app.status if app else None,
        }
    )


@router.delete("/execution-tokens/{entry_id}", status_code=204)
def revoke_token(entry_id: ID, request: Request, admin: Editor) -> Response:
    return revoke_app_token(entry_id, request, admin)


def revoke_app_token(
    entry_id: str, request: Request, admin: Editor, app_id: str | None = None
) -> Response:
    require(admin, "owner")
    with mutation(request, admin) as session:
        query = select(ExecutionToken.revoked_at, ExecutionToken.app_id).where(
            ExecutionToken.id == entry_id
        )
        if app_id is not None:
            query = query.where(ExecutionToken.app_id == app_id)
        row = found(session.execute(query).one_or_none())
        if row.revoked_at is None:
            session.execute(
                update(ExecutionToken)
                .where(ExecutionToken.id == entry_id)
                .values(revoked_at=func.now())
            )
            event(session, request, admin, "token.revoked", entry_id, app_id=row.app_id)
    return Response(status_code=204)


def delete_token_record(entry_id: str, app_id: str, request: Request, admin: Editor) -> Response:
    require(admin, "owner")
    with mutation(request, admin) as session:
        row = found(session.get(ExecutionToken, entry_id))
        if row.app_id != app_id:
            raise ApiError(404, "not_found", "Token not found")
        if row.deleted_at is None:
            row.deleted_at = datetime.now(UTC)
            row.revoked_at = row.revoked_at or row.deleted_at
            event(session, request, admin, "token.deleted", entry_id, app_id=app_id)
    return Response(status_code=204)
