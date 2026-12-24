from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import APIRouter, Request, Response
from sqlalchemy import func, select, update

from .. import schemas as s
from ..errors import ApiError
from .common import (
    ID,
    Editor,
    Limit,
    Offset,
    RecordFilter,
    User,
    event,
    found,
    list_page,
    mutation,
    require,
    services,
)
from .models import ExecutionToken, GatewayApp

router = APIRouter()


@router.get("/execution-tokens", response_model=s.Page[s.Token], response_model_exclude_none=False)
def list_tokens(
    request: Request,
    _admin: User,
    limit: Limit = 25,
    offset: Offset = 0,
    record_id: RecordFilter = None,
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
        .order_by(ExecutionToken.created_at.desc(), ExecutionToken.id.desc())
    )
    if record_id is not None:
        query = query.where(ExecutionToken.id == record_id)
    return list_page(request, query, limit, offset)


@router.post("/execution-tokens", status_code=201, response_model=s.IssuedToken)
def issue_token(payload: s.TokenCreate, request: Request, admin: Editor):
    require(admin, "owner")
    secret = "qgw_" + secrets.token_urlsafe(32)
    row = ExecutionToken(
        id=uuid4().hex,
        token_hash=hashlib.sha256(secret.encode()).hexdigest(),
        name=payload.name,
        app_id=payload.app_id,
        created_by=admin.id,
        expires_at=datetime.now(UTC) + timedelta(days=payload.expires_in_days),
    )
    with mutation(request, admin) as session:
        app = session.get(GatewayApp, payload.app_id)
        if (app is None and services(request).settings.app_registry_required) or (
            app is not None and app.status in {"disabled", "revoked"}
        ):
            raise ApiError(
                409,
                "app_token_unavailable",
                "Register and activate the application before issuing a token",
            )
        session.add(row)
        event(session, request, admin, "token.issued", row.id, app_id=payload.app_id)
        result = s.Token.model_validate(row)
    return {**result.model_dump(), "token": secret, "app_status": app.status if app else None}


@router.delete("/execution-tokens/{entry_id}", status_code=204)
def revoke_token(entry_id: ID, request: Request, admin: Editor) -> Response:
    require(admin, "owner")
    with mutation(request, admin) as session:
        row = found(
            session.execute(
                select(ExecutionToken.revoked_at).where(ExecutionToken.id == entry_id)
            ).one_or_none()
        )
        if row.revoked_at is None:
            session.execute(
                update(ExecutionToken)
                .where(ExecutionToken.id == entry_id)
                .values(revoked_at=func.now())
            )
            event(session, request, admin, "token.revoked", entry_id)
    return Response(status_code=204)
