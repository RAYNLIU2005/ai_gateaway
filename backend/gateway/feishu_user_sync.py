"""Verify a sender with the corresponding Feishu application's contact API."""

import re
from dataclasses import dataclass
from typing import Any

from psycopg import Connection
from psycopg.errors import UniqueViolation

from .audit import record
from .errors import ApiError
from .feishu_http import FeishuError, FeishuHTTPClient
from .schemas import FeishuContext


@dataclass(frozen=True, slots=True)
class ContactIdentity:
    union_id: str
    name: str | None


class FeishuContactClient(FeishuHTTPClient):
    def __init__(self, app_id: str, app_secret: str) -> None:
        super().__init__(app_id, app_secret, "contact")

    def lookup(self, open_id: str) -> ContactIdentity:
        if re.fullmatch(r"ou_[A-Za-z0-9_-]{1,125}", open_id) is None:
            raise ApiError(422, "invalid_mapping_context", "A Feishu sender Open ID is required")
        try:
            response = self.request(
                f"/contact/v3/users/{open_id}?user_id_type=open_id", token=self.tenant_token()
            )
        except FeishuError as exc:
            if exc.code == "feishu_41050":
                raise ApiError(
                    403, "feishu_identity_unverified", "Feishu denied sender lookup"
                ) from None
            raise ApiError(
                503, "feishu_contact_unavailable", "Feishu sender lookup failed"
            ) from None
        data = response.get("data")
        user = data.get("user") if isinstance(data, dict) else None
        if not isinstance(user, dict) or (
            user.get("open_id") != open_id or user.get("is_cross_tenant", False) is not False
        ):
            raise ApiError(403, "feishu_identity_unverified", "Feishu sender could not be verified")
        union_id = user.get("union_id")
        if not isinstance(union_id, str) or not re.fullmatch(r"on_[A-Za-z0-9_-]{1,125}", union_id):
            raise ApiError(
                403, "feishu_identity_unverified", "Feishu did not return a valid Union ID"
            )
        name = user.get("name")
        if isinstance(name, str):
            name = name.strip()
        return ContactIdentity(
            union_id,
            name
            if isinstance(name, str) and 0 < len(name) <= 100 and all(c.isprintable() for c in name)
            else None,
        )


def mapped_union_id(conn: Connection[dict[str, Any]], ctx: FeishuContext) -> str | None:
    row = conn.execute(
        "SELECT union_id FROM feishu_user_mapping WHERE app_id=%s AND open_id=%s",
        (ctx.app_id, ctx.sender_open_id),
    ).fetchone()
    return row["union_id"] if row else None


def register_mapping(
    conn: Connection[dict[str, Any]],
    ctx: FeishuContext,
    identity: ContactIdentity,
    *,
    request_id: str,
    token_id: str,
) -> None:
    existing = mapped_union_id(conn, ctx)
    if existing is not None:
        if existing != identity.union_id:
            raise ApiError(409, "mapping_identity_conflict", "Existing Feishu identity conflicts")
        return
    same_app = conn.execute(
        "SELECT 1 FROM feishu_user_mapping WHERE app_id=%s AND union_id=%s AND open_id<>%s",
        (ctx.app_id, identity.union_id, ctx.sender_open_id),
    ).fetchone()
    if same_app is not None:
        raise ApiError(409, "mapping_identity_conflict", "Existing Feishu identity conflicts")
    try:
        conn.execute(
            "INSERT INTO feishu_subjects (subject_type,subject_id,name) VALUES ('person',%s,%s) "
            "ON CONFLICT (subject_type,subject_id) DO NOTHING",
            (ctx.sender_open_id, identity.name or ctx.sender_open_id),
        )
        conn.execute(
            "INSERT INTO feishu_user_mapping (app_id,open_id,union_id) VALUES (%s,%s,%s)",
            (ctx.app_id, ctx.sender_open_id, identity.union_id),
        )
    except UniqueViolation:
        raise ApiError(
            409, "mapping_identity_conflict", "Existing Feishu identity conflicts"
        ) from None
    record(
        conn,
        request_id=request_id,
        actor=f"agent:{token_id}",
        action="feishu_user_mapping.created",
        resource=ctx.sender_open_id,
        details={"app_id": ctx.app_id, "message_id": ctx.message_id, "union_id": identity.union_id},
    )
