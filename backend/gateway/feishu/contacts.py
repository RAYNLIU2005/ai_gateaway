"""Verify a sender with the corresponding Feishu application's contact API."""

import re
from dataclasses import dataclass
from typing import Any

from psycopg import Connection
from psycopg.errors import UniqueViolation

from ..audit import record
from ..errors import ApiError
from ..schemas import FeishuContext
from .http import FeishuError, FeishuHTTPClient


@dataclass(frozen=True, slots=True)
class ContactIdentity:
    union_id: str
    name: str


@dataclass(frozen=True, slots=True)
class GroupIdentity:
    name: str


class FeishuContactClient(FeishuHTTPClient):
    def __init__(self, app_id: str, app_secret: str) -> None:
        super().__init__(app_id, app_secret, "contact")

    def lookup(self, open_id: str, *, require_name: bool = False) -> ContactIdentity:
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
        if (
            not isinstance(name, str)
            or not (name := name.strip())
            or len(name) > 100
            or not all(char.isprintable() for char in name)
        ):
            if require_name:
                raise ApiError(422, "feishu_name_unavailable", "Feishu did not return a user name")
            name = union_id[:100]
        return ContactIdentity(union_id, name)

    def lookup_group(self, chat_id: str) -> GroupIdentity:
        if re.fullmatch(r"oc_[A-Za-z0-9_-]{1,125}", chat_id) is None:
            raise ApiError(422, "invalid_mapping_context", "A Feishu group chat ID is required")
        try:
            response = self.request(f"/im/v1/chats/{chat_id}", token=self.tenant_token())
        except FeishuError as exc:
            if exc.code == "feishu_41050":
                raise ApiError(
                    403, "feishu_conversation_unverified", "Feishu denied group lookup"
                ) from None
            raise ApiError(
                503, "feishu_conversation_unavailable", "Feishu group lookup failed"
            ) from None
        data = response.get("data")
        name = data.get("name") if isinstance(data, dict) else None
        if (
            not isinstance(name, str)
            or not (name := name.strip())
            or len(name) > 100
            or not all(char.isprintable() for char in name)
        ):
            raise ApiError(
                403, "feishu_conversation_unverified", "Feishu did not return a valid group name"
            )
        return GroupIdentity(name)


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
    legacy = conn.execute(
        "SELECT name FROM feishu_subjects WHERE subject_type='person' AND subject_id=%s",
        (ctx.sender_open_id,),
    ).fetchone()
    if legacy is not None and ctx.sender_open_id != identity.union_id:
        conflict = conn.execute(
            """
            SELECT 1
            FROM object_grants old
            JOIN object_grants current
              ON current.subject_type='person' AND current.subject_id=%s
             AND current.schema=old.schema
             AND current.object_name=old.object_name AND current.revoked_at IS NULL
            WHERE old.subject_type='person' AND old.subject_id=%s AND old.revoked_at IS NULL
            LIMIT 1
            """,
            (identity.union_id, ctx.sender_open_id),
        ).fetchone()
        if conflict is not None:
            raise ApiError(409, "mapping_identity_conflict", "Existing personal subjects conflict")
    if existing is not None:
        conn.execute(
            "INSERT INTO feishu_subjects (subject_type,subject_id,name) VALUES ('person',%s,%s) "
            "ON CONFLICT (subject_type,subject_id) DO NOTHING",
            (identity.union_id, identity.name),
        )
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
            (identity.union_id, identity.name),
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


def register_group(
    conn: Connection[dict[str, Any]],
    ctx: FeishuContext,
    identity: GroupIdentity,
    *,
    request_id: str,
    token_id: str,
) -> None:
    inserted = conn.execute(
        "INSERT INTO feishu_subjects (subject_type,subject_id,name) VALUES ('group',%s,%s) "
        "ON CONFLICT (subject_type,subject_id) DO NOTHING RETURNING subject_id",
        (ctx.chat_id, identity.name),
    ).fetchone()
    if inserted is None:
        return
    record(
        conn,
        request_id=request_id,
        actor=f"agent:{token_id}",
        action="feishu_subject.created",
        resource=ctx.chat_id,
        details={
            "subject_type": "group",
            "app_id": ctx.app_id,
            "message_id": ctx.message_id,
            "name": identity.name,
        },
    )


def observe_participant(conn: Connection[dict[str, Any]], ctx: FeishuContext) -> bool:
    """Record a trusted interaction independently of personal grants and directory access."""
    row = conn.execute(
        """
        INSERT INTO feishu_group_participants (app_id,chat_id,open_id)
        VALUES (%s,%s,%s)
        ON CONFLICT (app_id,chat_id,open_id) DO UPDATE SET
            last_seen_at=greatest(feishu_group_participants.last_seen_at,now())
        RETURNING checked_at IS NULL OR checked_at < now() -
            CASE WHEN union_id IS NULL THEN interval '5 minutes' ELSE interval '1 day' END AS due
    """,
        (ctx.app_id, ctx.chat_id, ctx.sender_open_id),
    ).fetchone()
    return bool(row and row["due"])


def sender_snapshot(
    conn: Connection[dict[str, Any]], ctx: FeishuContext
) -> tuple[str | None, str | None]:
    if ctx.chat_type == "group":
        row = conn.execute(
            """
            SELECT name,union_id FROM feishu_group_participants
            WHERE app_id=%s AND chat_id=%s AND open_id=%s
        """,
            (ctx.app_id, ctx.chat_id, ctx.sender_open_id),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT s.name,m.union_id FROM feishu_user_mapping m
            LEFT JOIN feishu_subjects s ON s.subject_type='person' AND s.subject_id=m.union_id
            WHERE m.app_id=%s AND m.open_id=%s AND m.disabled_at IS NULL
        """,
            (ctx.app_id, ctx.sender_open_id),
        ).fetchone()
    return (row["name"], row["union_id"]) if row else (None, None)
