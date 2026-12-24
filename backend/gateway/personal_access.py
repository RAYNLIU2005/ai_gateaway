"""Resolve verified personal bindings by Feishu Union ID."""

from dataclasses import dataclass
from typing import Any

from psycopg import Connection

from .errors import ApiError
from .schemas import FeishuContext, SubjectType


@dataclass(frozen=True, slots=True)
class GrantSubject:
    kind: SubjectType
    app_id: str
    subject_id: str
    union_id: str | None = None

    def key(self) -> tuple[str, str, str]:
        return self.kind, self.app_id, self.subject_id


def grant_subject(conn: Connection[dict[str, Any]], ctx: FeishuContext) -> GrantSubject:
    kind, subject_id = ctx.subject()
    if kind == "group":
        return GrantSubject(kind, ctx.app_id, subject_id)
    row = conn.execute(
        """
        SELECT union_id, disabled_at IS NULL AS enabled
        FROM feishu_user_mapping
        WHERE app_id=%s AND open_id=%s
        """,
        (ctx.app_id, subject_id),
    ).fetchone()
    if row is None:
        return GrantSubject(kind, ctx.app_id, subject_id)
    if not row["enabled"]:
        raise ApiError(403, "personal_scope_unavailable", "Shared personal scope is unavailable")
    return GrantSubject("person", ctx.app_id, row["union_id"], row["union_id"])
