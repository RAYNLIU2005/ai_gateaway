from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import APIRouter, Request, Response

from .. import schemas as s
from .common import (
    ID,
    Editor,
    Limit,
    Offset,
    User,
    event,
    fetch_one,
    list_page,
    mutation,
    require,
)

router = APIRouter()


@router.get("/execution-tokens", response_model=s.Page[s.Token])
def list_tokens(request: Request, _admin: User, limit: Limit = 25, offset: Offset = 0):
    return list_page(request, "execution_tokens", limit, offset)


@router.post("/execution-tokens", status_code=201, response_model=s.IssuedToken)
def issue_token(payload: s.TokenCreate, request: Request, admin: Editor):
    require(admin, "owner")
    secret = "qgw_" + secrets.token_urlsafe(32)
    with mutation(request, admin) as conn:
        row = fetch_one(
            conn,
            """
            INSERT INTO execution_tokens (id, token_hash, name, app_id, tenant_key,
                                          created_by, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id, name, app_id, tenant_key, expires_at, revoked_at, created_at
            """,
            (
                uuid4().hex,
                hashlib.sha256(secret.encode()).hexdigest(),
                payload.name,
                payload.app_id,
                payload.tenant_key,
                admin.id,
                datetime.now(UTC) + timedelta(days=payload.expires_in_days),
            ),
        )
        event(conn, request, admin, "token.issued", row["id"], app_id=payload.app_id)
    return {**row, "token": secret}


@router.delete("/execution-tokens/{entry_id}", status_code=204)
def revoke_token(entry_id: ID, request: Request, admin: Editor) -> Response:
    require(admin, "owner")
    with mutation(request, admin) as conn:
        row = fetch_one(conn, "SELECT revoked_at FROM execution_tokens WHERE id=%s", (entry_id,))
        if row["revoked_at"] is None:
            conn.execute("UPDATE execution_tokens SET revoked_at=now() WHERE id=%s", (entry_id,))
            event(conn, request, admin, "token.revoked", entry_id)
    return Response(status_code=204)
