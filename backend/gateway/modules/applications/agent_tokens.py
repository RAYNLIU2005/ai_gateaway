from __future__ import annotations

import hashlib
import re
from typing import Any

from psycopg import Connection

from gateway.errors import ApiError

TOKEN = re.compile(r"(?i:Bearer) (qgw_[A-Za-z0-9_-]{43})\Z")
Conn = Connection[dict[str, Any]]


def lookup_agent_token(conn: Conn, authorization: list[str]) -> dict[str, Any] | None:
    match = TOKEN.fullmatch(authorization[0]) if len(authorization) == 1 else None
    if not match:
        return None
    digest = hashlib.sha256(match[1].encode("ascii")).hexdigest()
    return conn.execute(
        "SELECT id,name,app_id FROM execution_tokens "
        "WHERE token_hash=%s AND revoked_at IS NULL AND expires_at > now()",
        (digest,),
    ).fetchone()


def require_agent_scope(
    token: dict[str, Any] | None, *, app_id: str | None = None
) -> dict[str, Any]:
    if token is None:
        raise ApiError(401, "invalid_execution_token", "A valid execution token is required")
    if app_id is not None and token["app_id"] != app_id:
        raise ApiError(403, "source_scope_mismatch", "Source is outside the token scope")
    return token
